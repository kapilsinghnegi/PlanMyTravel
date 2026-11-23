"""Constraint-based schedule builder with zone clustering, practical meal slots,
opening-hour compatibility, excursion separation, and zero midnight wrapping.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import replace
from typing import Any

from planmytravel.planning.booking import BookingLinkBuilder
from planmytravel.planning.geo.distance import DistanceCalculator
from planmytravel.planning.geo.planner import GeographicPlanner, GeoLocation
from planmytravel.planning.geo.travel_time import TransportMode, TravelTimeEstimator
from planmytravel.planning.interfaces import (
    AttractionCandidate,
    ItineraryPlan,
    PlannedDay,
    PlanningConstraints,
    ScheduleBuilder,
    ScheduledActivity,
)
from planmytravel.planning.zones import extract_mentioned_distance_km

DAY_START_MINUTES = 9 * 60  # 09:00
ARRIVAL_START_MINUTES = 11 * 60  # 11:00 when arriving on Day 1
EXCURSION_START_MINUTES = 8 * 60  # 08:00 departure for day trips
DAY_END_LIMIT_MINUTES = 21 * 60 + 30  # 21:30 hard cutoff (never crosses midnight)
DEPARTURE_END_LIMIT_MINUTES = 16 * 60  # 16:00 wrap-up on final departure day

LUNCH_TARGET_MINUTES = 12 * 60 + 30  # 12:30
LUNCH_DURATION_MINUTES = 75
DINNER_TARGET_MINUTES = 19 * 60  # 19:00
DINNER_DURATION_MINUTES = 90

_OPENING_RANGE_RE = re.compile(r"(\d{1,2}):(\d{2})\s*[-\u2013to]+\s*(\d{1,2}):(\d{2})")


def _minutes_to_time_str(total_minutes: int) -> str:
    """Convert non-negative linear minutes from midnight to HH:MM without wrapping past 23:59."""
    clamped = max(0, min(total_minutes, 23 * 60 + 59))
    return f"{clamped // 60:02d}:{clamped % 60:02d}"


def _time_str_to_minutes(time_str: str) -> int:
    parts = time_str.split(":")
    return int(parts[0]) * 60 + int(parts[1])


def _parse_opening_window(opening_hours: str | None) -> tuple[int, int] | None:
    if not opening_hours:
        return None
    match = _OPENING_RANGE_RE.search(opening_hours)
    if not match:
        return None
    open_m = int(match.group(1)) * 60 + int(match.group(2))
    close_m = int(match.group(3)) * 60 + int(match.group(4))
    if close_m <= open_m:
        return None
    return open_m, close_m


def _deduplicate_activity_images(days: list[PlannedDay]) -> list[PlannedDay]:
    """Ensure identical ``image_url`` thumbnails do not repeat across itinerary activities."""
    seen_urls: set[str] = set()
    updated_days: list[PlannedDay] = []
    strip_keys = {
        "image_url",
        "image_source_name",
        "image_source_url",
        "image_source_domain",
        "image_alt_text",
        "image_attribution",
        "image_license",
        "image_license_url",
        "image_reuse_status",
    }
    for day in days:
        updated_acts: list[ScheduledActivity] = []
        changed = False
        for act in day.activities:
            img_url = act.metadata.get("image_url")
            if isinstance(img_url, str) and img_url:
                if img_url in seen_urls:
                    cleaned_meta = {k: v for k, v in act.metadata.items() if k not in strip_keys}
                    updated_acts.append(replace(act, metadata=cleaned_meta))
                    changed = True
                    continue
                seen_urls.add(img_url)
            updated_acts.append(act)
        updated_days.append(replace(day, activities=updated_acts) if changed else day)
    return updated_days


def _pace_capacity(pace: str) -> int:
    p = (pace or "moderate").lower().strip()
    if p in ("relaxed", "slow", "easy"):
        return 2
    if p in ("packed", "fast", "active", "intensive"):
        return 4
    return 3


def compute_day_feasibility_score(
    *,
    activities: list[ScheduledActivity],
    is_excursion_day: bool,
) -> int:
    """Compute a deterministic feasibility score (0-100) for one planned day."""
    score = 100
    prev_end = 0
    sightseeing_count = 0
    total_transit = 0
    has_lunch = False
    has_dinner = False

    for act in activities:
        if not act.start_time or not act.end_time:
            continue
        start_m = _time_str_to_minutes(act.start_time)
        end_m = _time_str_to_minutes(act.end_time)

        if end_m < start_m or end_m > 23 * 60 + 59:
            score -= 40
        if start_m < prev_end:
            score -= 25
        prev_end = max(prev_end, end_m)

        if act.activity_type in ("activity", "attraction"):
            sightseeing_count += 1
        if act.activity_type == "meal":
            meal_type = str(act.metadata.get("meal_type") or "")
            if meal_type == "lunch" and 11 * 60 <= start_m <= 15 * 60:
                has_lunch = True
            elif meal_type == "dinner" and 18 * 60 <= start_m <= 21 * 60 + 30:
                has_dinner = True

        if act.travel_from_prev_duration_minutes:
            total_transit += act.travel_from_prev_duration_minutes

    max_sights = 2 if is_excursion_day else 4
    if sightseeing_count > max_sights:
        score -= 15 * (sightseeing_count - max_sights)

    if not has_lunch:
        score -= 10
    if not has_dinner and prev_end >= 17 * 60:
        score -= 10
    if total_transit > 240 and not is_excursion_day:
        score -= 20
    if prev_end > DAY_END_LIMIT_MINUTES:
        score -= 20

    return max(0, min(100, score))


class BalancedScheduleBuilder(ScheduleBuilder):
    """Builds realistic, geographically grouped, non-overlapping day schedules."""

    def __init__(
        self,
        travel_estimator: TravelTimeEstimator | None = None,
    ) -> None:
        self.travel_estimator = travel_estimator or TravelTimeEstimator()

    def build_day_schedule(
        self,
        day_number: int,
        day_date: dt.date | None,
        attractions: list[AttractionCandidate],
        constraints: PlanningConstraints,
    ) -> PlannedDay:
        """Construct one practical day schedule without midnight wrapping or meal bugs."""
        is_excursion = any(a.is_day_trip for a in attractions)
        zone_name = next((a.geographic_zone for a in attractions if a.geographic_zone), None)
        if is_excursion:
            return self._build_excursion_day(
                day_number=day_number,
                day_date=day_date,
                attractions=attractions,
                constraints=constraints,
                zone_name=zone_name,
            )

        return self._build_city_day(
            day_number=day_number,
            day_date=day_date,
            attractions=attractions,
            constraints=constraints,
            zone_name=zone_name,
            is_arrival_day=(day_number == 1 and bool(constraints.departure_location)),
            is_departure_day=(constraints.days_count > 1 and day_number == constraints.days_count),
        )

    def _build_excursion_day(
        self,
        *,
        day_number: int,
        day_date: dt.date | None,
        attractions: list[AttractionCandidate],
        constraints: PlanningConstraints,
        zone_name: str | None,
    ) -> PlannedDay:
        destination = constraints.destination
        primary = attractions[0]
        region = zone_name or primary.location_name or primary.name
        mentioned_km = extract_mentioned_distance_km(
            f"{primary.location_name or ''} {primary.description}"
        )
        transfer_est = self.travel_estimator.estimate_zone_transfer(
            origin_zone=f"Central {destination}",
            dest_zone=region,
            is_excursion=True,
            mentioned_distance_km=mentioned_km,
        )
        one_way_mins = min(210, max(60, transfer_est.duration_minutes))

        activities: list[ScheduledActivity] = []
        order = 0
        curr = EXCURSION_START_MINUTES

        # 1. Morning departure transfer
        arr_mins = curr + one_way_mins
        activities.append(
            ScheduledActivity(
                order_index=order,
                title=f"Transfer to {region}",
                description=(f"Depart {destination} for {region}. {transfer_est.disclaimer}"),
                activity_type="transport",
                start_time=_minutes_to_time_str(curr),
                end_time=_minutes_to_time_str(arr_mins),
                duration_minutes=one_way_mins,
                location_name=region,
                currency=constraints.budget_currency,
                metadata={
                    "travel_mode": transfer_est.mode.value,
                    "is_approximate_travel": True,
                    "travel_disclaimer": transfer_est.disclaimer,
                    "is_excursion": True,
                },
            )
        )
        order += 1
        curr = arr_mins

        # 2. Primary excursion (capped so afternoon + return fits before evening)
        excursion_dur = min(270, max(120, primary.estimated_duration_minutes or 240))
        # Split with lunch if excursion starts before 11:30 and spans afternoon or has 2 spots
        if curr < 11 * 60 + 30 and (excursion_dur > 150 or len(attractions) > 1):
            target_part = (
                primary.estimated_duration_minutes or 120
                if len(attractions) > 1
                else LUNCH_TARGET_MINUTES - curr
            )
            morning_part = min(150, max(90, target_part))
            morning_end = curr + morning_part
            activities.append(
                self._candidate_to_activity(
                    primary,
                    order_index=order,
                    start_mins=curr,
                    end_mins=morning_end,
                    duration_mins=morning_part,
                    destination=destination,
                    is_excursion=True,
                )
            )
            order += 1
            curr = morning_end + 15

            lunch_start = max(curr, 12 * 60 + 15)
            lunch_end = lunch_start + 60
            activities.append(
                self._make_meal_activity(
                    order_index=order,
                    meal_type="lunch",
                    start_mins=lunch_start,
                    end_mins=lunch_end,
                    area=region,
                    destination=destination,
                    currency=constraints.budget_currency,
                    restaurant=None,
                    transit_mins=15,
                )
            )
            order += 1
            curr = lunch_end + 15

            remaining_ex_dur = min(150, max(60, excursion_dur - morning_part))
            # Allow secondary attraction in same excursion zone if time remains
            if len(attractions) > 1 and curr + remaining_ex_dur + one_way_mins <= 19 * 60:
                sec = attractions[1]
                sec_end = curr + remaining_ex_dur
                activities.append(
                    self._candidate_to_activity(
                        sec,
                        order_index=order,
                        start_mins=curr,
                        end_mins=sec_end,
                        duration_mins=remaining_ex_dur,
                        destination=destination,
                        is_excursion=True,
                    )
                )
                order += 1
                curr = sec_end
            else:
                # Scenic viewpoints / rest around primary excursion
                rest_end = curr + 90
                activities.append(
                    ScheduledActivity(
                        order_index=order,
                        title=f"Explore {region} Surroundings & Rest",
                        description=(
                            f"Leisurely scenic walk and local tea break around {region} "
                            "before heading back."
                        ),
                        activity_type="relaxation",
                        start_time=_minutes_to_time_str(curr),
                        end_time=_minutes_to_time_str(rest_end),
                        duration_minutes=90,
                        location_name=region,
                        currency=constraints.budget_currency,
                        metadata={"geographic_zone": region, "is_free_assumption": True},
                    )
                )
                order += 1
                curr = rest_end
        else:
            ex_end = min(curr + excursion_dur, 17 * 60)
            activities.append(
                self._candidate_to_activity(
                    primary,
                    order_index=order,
                    start_mins=curr,
                    end_mins=ex_end,
                    duration_mins=ex_end - curr,
                    destination=destination,
                    is_excursion=True,
                )
            )
            order += 1
            curr = ex_end

        # 3. Return transfer back to base city
        curr += 15
        ret_end = min(curr + one_way_mins, 20 * 60 + 15)
        activities.append(
            ScheduledActivity(
                order_index=order,
                title=f"Return Transfer to {destination}",
                description=f"Drive back from {region} to {destination}. {transfer_est.disclaimer}",
                activity_type="transport",
                start_time=_minutes_to_time_str(curr),
                end_time=_minutes_to_time_str(ret_end),
                duration_minutes=ret_end - curr,
                location_name=destination,
                currency=constraints.budget_currency,
                metadata={
                    "travel_mode": transfer_est.mode.value,
                    "is_approximate_travel": True,
                    "travel_disclaimer": transfer_est.disclaimer,
                },
            )
        )
        order += 1
        curr = ret_end

        # 4. Dinner back in base city (before 21:30)
        dinner_start = max(curr + 20, DINNER_TARGET_MINUTES)
        dinner_start = min(dinner_start, 20 * 60 + 30)
        dinner_end = min(dinner_start + 75, DAY_END_LIMIT_MINUTES)
        rest_pick = self._pick_restaurant(constraints.restaurants, day_number, "dinner", None)
        activities.append(
            self._make_meal_activity(
                order_index=order,
                meal_type="dinner",
                start_mins=dinner_start,
                end_mins=dinner_end,
                area=f"Central {destination}",
                destination=destination,
                currency=constraints.budget_currency,
                restaurant=rest_pick,
                transit_mins=15,
            )
        )

        score = compute_day_feasibility_score(activities=activities, is_excursion_day=True)
        rep_img_att = next((a for a in attractions if a.image_url), primary)
        return PlannedDay(
            day_number=day_number,
            date=day_date,
            title=f"Day Trip: {primary.name}",
            description=f"Dedicated full-day excursion to {region} with road transfers.",
            notes=(
                "Allow buffer for mountain or regional traffic; confirm weather and local "
                "transport conditions before departure."
            ),
            activities=activities,
            geographic_zone=region,
            theme=f"Excursion to {region}",
            feasibility_score=score,
            image_url=rep_img_att.image_url,
            image_search_url=rep_img_att.image_search_url
            or BookingLinkBuilder.google_images_search_url(primary.name, destination=destination),
            image_source_name=rep_img_att.image_source_name,
            image_source_url=rep_img_att.image_source_url,
            image_attribution=rep_img_att.image_attribution,
            image_license=rep_img_att.image_license,
            image_license_url=rep_img_att.image_license_url,
            image_alt_text=rep_img_att.image_alt_text,
        )

    def _build_city_day(
        self,
        *,
        day_number: int,
        day_date: dt.date | None,
        attractions: list[AttractionCandidate],
        constraints: PlanningConstraints,
        zone_name: str | None,
        is_arrival_day: bool,
        is_departure_day: bool,
    ) -> PlannedDay:
        destination = constraints.destination
        area = zone_name or f"Central {destination}"
        activities: list[ScheduledActivity] = []
        order = 0

        curr = ARRIVAL_START_MINUTES if is_arrival_day else DAY_START_MINUTES
        end_limit = DEPARTURE_END_LIMIT_MINUTES if is_departure_day else DAY_END_LIMIT_MINUTES
        prev_lat: float | None = None
        prev_lon: float | None = None
        prev_zone: str | None = area

        # Arrival check-in context on Day 1 when departure location is provided
        if is_arrival_day:
            activities.append(
                ScheduledActivity(
                    order_index=order,
                    title=f"Arrival & Check-in in {destination}",
                    description=(
                        f"Arrive from {constraints.departure_location}, transfer to your stay, "
                        "and freshen up before exploring."
                    ),
                    activity_type="lodging",
                    start_time=_minutes_to_time_str(9 * 60 + 30),
                    end_time=_minutes_to_time_str(ARRIVAL_START_MINUTES),
                    duration_minutes=90,
                    location_name=area,
                    currency=constraints.budget_currency,
                    metadata={"geographic_zone": area, "is_free_assumption": True},
                )
            )
            order += 1

        # Partition attractions into morning (before lunch) and afternoon (after lunch)
        morning_atts: list[AttractionCandidate] = []
        afternoon_atts: list[AttractionCandidate] = []

        for att in attractions:
            dur = min(210, max(45, att.estimated_duration_minutes or 90))
            best = (att.best_time_of_day or "").lower()
            if "evening" in best or "afternoon" in best or "sunset" in best:
                afternoon_atts.append(att)
            elif not morning_atts and curr + dur <= LUNCH_TARGET_MINUTES + 45:
                morning_atts.append(att)
            else:
                afternoon_atts.append(att)

        # Schedule morning attractions
        for idx, att in enumerate(morning_atts):
            transit_mins, dist_km, mode, disclaimer = self._calc_transit(
                prev_lat,
                prev_lon,
                att.latitude,
                att.longitude,
                prev_zone=prev_zone,
                next_zone=att.geographic_zone,
            )
            start_m = curr + (transit_mins if idx > 0 or is_arrival_day else 0)
            # Respect opening hours if known
            window = _parse_opening_window(att.opening_hours)
            if window and start_m < window[0]:
                start_m = window[0]

            dur = min(180, max(45, att.estimated_duration_minutes or 90))
            end_m = start_m + dur
            if end_m > 13 * 60 + 45:
                # Defer to afternoon if morning doesn't fit cleanly
                afternoon_atts.insert(0, att)
                continue

            activities.append(
                self._candidate_to_activity(
                    att,
                    order_index=order,
                    start_mins=start_m,
                    end_mins=end_m,
                    duration_mins=dur,
                    destination=destination,
                    transit_mins=transit_mins if idx > 0 or is_arrival_day else None,
                    dist_km=dist_km if idx > 0 or is_arrival_day else None,
                    travel_mode=mode,
                    travel_disclaimer=disclaimer,
                )
            )
            order += 1
            curr = end_m
            prev_lat, prev_lon = att.latitude, att.longitude
            prev_zone = att.geographic_zone or area

        # Schedule Lunch in proper midday window (12:15 - 14:15)
        lunch_transit = 15
        lunch_start = max(curr + lunch_transit, LUNCH_TARGET_MINUTES)
        lunch_start = min(lunch_start, 13 * 60 + 45)
        lunch_end = lunch_start + LUNCH_DURATION_MINUTES
        lunch_rest = self._pick_restaurant(constraints.restaurants, day_number, "lunch", area)
        activities.append(
            self._make_meal_activity(
                order_index=order,
                meal_type="lunch",
                start_mins=lunch_start,
                end_mins=lunch_end,
                area=area,
                destination=destination,
                currency=constraints.budget_currency,
                restaurant=lunch_rest,
                transit_mins=lunch_transit,
            )
        )
        order += 1
        curr = lunch_end

        # Schedule afternoon attractions (strictly honoring end cutoff & opening hours)
        for att in afternoon_atts:
            transit_mins, dist_km, mode, disclaimer = self._calc_transit(
                prev_lat,
                prev_lon,
                att.latitude,
                att.longitude,
                prev_zone=prev_zone,
                next_zone=att.geographic_zone,
            )
            start_m = curr + transit_mins
            dur = min(180, max(45, att.estimated_duration_minutes or 90))
            window = _parse_opening_window(att.opening_hours)
            if window and start_m + dur > window[1]:
                # Fits only if shortened or skip overflow
                available = window[1] - start_m
                if available < 45:
                    continue
                dur = available

            # Must finish with room for evening rest/dinner (or departure cutoff)
            latest_finish = end_limit if is_departure_day else (DINNER_TARGET_MINUTES - 15)
            if start_m + dur > latest_finish:
                available = latest_finish - start_m
                if available < 45:
                    continue
                dur = available

            end_m = start_m + dur
            activities.append(
                self._candidate_to_activity(
                    att,
                    order_index=order,
                    start_mins=start_m,
                    end_mins=end_m,
                    duration_mins=dur,
                    destination=destination,
                    transit_mins=transit_mins,
                    dist_km=dist_km,
                    travel_mode=mode,
                    travel_disclaimer=disclaimer,
                )
            )
            order += 1
            curr = end_m
            prev_lat, prev_lon = att.latitude, att.longitude
            prev_zone = att.geographic_zone or area

        # If this is a leisure / thematic day, add authentic themed blocks
        if not attractions:
            activities, curr, order = self._populate_themed_leisure_blocks(
                activities=activities,
                order=order,
                curr=curr,
                day_number=day_number,
                area=area,
                constraints=constraints,
                is_departure_day=is_departure_day,
            )

        # Departure transfer on final day vs Evening Dinner on regular days
        if is_departure_day:
            dep_start = max(curr + 15, 14 * 60 + 30)
            dep_end = min(dep_start + 60, DEPARTURE_END_LIMIT_MINUTES)
            if dep_end > dep_start:
                activities.append(
                    ScheduledActivity(
                        order_index=order,
                        title=f"Check-out & Departure Transfer ({destination})",
                        description=(
                            "Hotel check-out and transfer to station/airport for your return"
                            + (
                                f" to {constraints.departure_location}."
                                if constraints.departure_location
                                else "."
                            )
                        ),
                        activity_type="transport",
                        start_time=_minutes_to_time_str(dep_start),
                        end_time=_minutes_to_time_str(dep_end),
                        duration_minutes=dep_end - dep_start,
                        location_name=destination,
                        currency=constraints.budget_currency,
                        metadata={"travel_mode": "driving", "is_approximate_travel": True},
                    )
                )
        else:
            # Optional rest / evening stroll buffer when finishing afternoon early
            if curr <= 17 * 60 + 15:
                rest_start = curr + 15
                rest_end = min(rest_start + 75, DINNER_TARGET_MINUTES - 15)
                if rest_end - rest_start >= 30:
                    activities.append(
                        ScheduledActivity(
                            order_index=order,
                            title=f"Evening Stroll & Rest in {area}",
                            description=(
                                f"Unwind at your hotel or browse local cafés and markets in {area}."
                            ),
                            activity_type="relaxation",
                            start_time=_minutes_to_time_str(rest_start),
                            end_time=_minutes_to_time_str(rest_end),
                            duration_minutes=rest_end - rest_start,
                            location_name=area,
                            currency=constraints.budget_currency,
                            metadata={"geographic_zone": area, "is_free_assumption": True},
                        )
                    )
                    order += 1
                    curr = rest_end

            dinner_start = max(curr + 15, DINNER_TARGET_MINUTES)
            dinner_start = min(dinner_start, 20 * 60)
            dinner_end = min(dinner_start + DINNER_DURATION_MINUTES, DAY_END_LIMIT_MINUTES)
            dinner_rest = self._pick_restaurant(constraints.restaurants, day_number, "dinner", area)
            activities.append(
                self._make_meal_activity(
                    order_index=order,
                    meal_type="dinner",
                    start_mins=dinner_start,
                    end_mins=dinner_end,
                    area=area,
                    destination=destination,
                    currency=constraints.budget_currency,
                    restaurant=dinner_rest,
                    transit_mins=15,
                )
            )

        # Ensure strict chronological ordering
        activities.sort(
            key=lambda a: (_time_str_to_minutes(a.start_time or "00:00"), a.order_index)
        )
        normalized_acts = [
            ScheduledActivity(
                order_index=idx,
                title=a.title,
                description=a.description,
                activity_type=a.activity_type,
                start_time=a.start_time,
                end_time=a.end_time,
                duration_minutes=a.duration_minutes,
                location_name=a.location_name,
                location_address=a.location_address,
                latitude=a.latitude,
                longitude=a.longitude,
                cost_amount=a.cost_amount,
                currency=a.currency,
                source_evidence_ids=a.source_evidence_ids,
                travel_from_prev_duration_minutes=a.travel_from_prev_duration_minutes,
                travel_from_prev_distance_km=a.travel_from_prev_distance_km,
                metadata=a.metadata,
            )
            for idx, a in enumerate(activities)
        ]

        day_title, day_theme = self._generate_day_title(
            day_number=day_number,
            attractions=attractions,
            area=area,
            destination=destination,
            is_arrival_day=is_arrival_day,
            is_departure_day=is_departure_day,
            interests=constraints.interests,
        )
        rep_att = next((a for a in attractions if a.image_url), None) or (
            attractions[0] if attractions else None
        )
        score = compute_day_feasibility_score(activities=normalized_acts, is_excursion_day=False)
        return PlannedDay(
            day_number=day_number,
            date=day_date,
            title=day_title,
            description=(
                f"Focused exploration of {area} with realistic pacing and meal breaks."
                if attractions
                else f"Balanced leisure, dining, and local discovery in {destination}."
            ),
            notes=(
                "Opening hours marked unverified should be confirmed before visiting."
                if any(not a.metadata.get("opening_hours_verified", True) for a in normalized_acts)
                else None
            ),
            activities=normalized_acts,
            geographic_zone=area,
            theme=day_theme,
            feasibility_score=score,
            image_url=rep_att.image_url if rep_att else None,
            image_search_url=(
                rep_att.image_search_url
                if rep_att
                else BookingLinkBuilder.google_images_search_url(area, destination=destination)
            ),
            image_source_name=rep_att.image_source_name if rep_att else None,
            image_source_url=rep_att.image_source_url if rep_att else None,
            image_attribution=rep_att.image_attribution if rep_att else None,
            image_license=rep_att.image_license if rep_att else None,
            image_license_url=rep_att.image_license_url if rep_att else None,
            image_alt_text=rep_att.image_alt_text if rep_att else None,
        )

    def _populate_themed_leisure_blocks(
        self,
        *,
        activities: list[ScheduledActivity],
        order: int,
        curr: int,
        day_number: int,
        area: str,
        constraints: PlanningConstraints,
        is_departure_day: bool,
    ) -> tuple[list[ScheduledActivity], int, int]:
        """Populate distinct morning/afternoon blocks for leisure/interest/departure days."""
        destination = constraints.destination
        interests = [i.strip() for i in constraints.interests if i.strip()]

        if is_departure_day:
            # Insert morning packing/souvenir walk before lunch
            activities.insert(
                0,
                ScheduledActivity(
                    order_index=0,
                    title=f"Local Market & Souvenir Walk ({destination})",
                    description=(
                        f"Pick up local crafts, snacks, or regional tea in {destination} "
                        "before packing."
                    ),
                    activity_type="activity",
                    start_time="09:30",
                    end_time="11:30",
                    duration_minutes=120,
                    location_name=area,
                    currency=constraints.budget_currency,
                    metadata={
                        "geographic_zone": area,
                        "opening_hours_verified": False,
                        "is_free_assumption": True,
                        "image_search_url": BookingLinkBuilder.google_images_search_url(
                            f"{destination} local market"
                        ),
                    },
                ),
            )
            return activities, curr, order + 1

        # Cycle through interest-driven morning + afternoon suggestions so no two days match
        interest_pick = (
            interests[(day_number - 1) % len(interests)] if interests else "local culture"
        )
        low_int = interest_pick.lower()

        if any(k in low_int for k in ("astro", "star", "sky", "night")):
            morning_title = f"Morning Park Stroll & Café Time in {area}"
            morning_desc = (
                f"Easy morning walk, coffee, and journal time ahead of evening stargazing "
                f"near {destination}."
            )
            aft_title = f"Clear-Sky Sunset Viewpoint & Stargazing ({destination})"
            aft_desc = (
                f"Head to a low-light scenic ridge outside {destination} for sunset views and "
                "evening astronomical observation (weather permitting)."
            )
            aft_start, aft_end = 16 * 60 + 30, 18 * 60 + 30
        elif any(k in low_int for k in ("hike", "trek", "nature", "trail")):
            morning_title = f"Scenic Nature Trail & Reserve Walk ({area})"
            morning_desc = (
                f"Half-day morning walk along shaded local trails and greenbelts around "
                f"{destination}."
            )
            aft_title = f"Neighborhood Cafés & Handicrafts ({area})"
            aft_desc = (
                f"Relaxed afternoon exploring artisanal shops and local tea houses in "
                f"{destination}."
            )
            aft_start, aft_end = 14 * 60 + 30, 16 * 60 + 30
        else:
            morning_title = f"{interest_pick.title()} Discovery Walk in {destination}"
            morning_desc = (
                f"Explore neighborhood streets, bookshops, and highlights focused on "
                f"{interest_pick}."
            )
            aft_title = f"Leisure & Local Neighbourhood Exploration ({area})"
            aft_desc = (
                f"Unstructured afternoon to revisit favorite spots or relax at your own pace in "
                f"{destination}."
            )
            aft_start, aft_end = 14 * 60 + 30, 16 * 60 + 30

        # Insert morning activity before Lunch
        activities.insert(
            0,
            ScheduledActivity(
                order_index=0,
                title=morning_title,
                description=morning_desc,
                activity_type="activity",
                start_time="09:30",
                end_time="11:45",
                duration_minutes=135,
                location_name=area,
                currency=constraints.budget_currency,
                metadata={
                    "geographic_zone": area,
                    "opening_hours_verified": False,
                    "is_free_assumption": True,
                    "image_search_url": BookingLinkBuilder.google_images_search_url(
                        morning_title, destination=destination
                    ),
                },
            ),
        )
        order += 1

        activities.append(
            ScheduledActivity(
                order_index=order,
                title=aft_title,
                description=aft_desc,
                activity_type="relaxation",
                start_time=_minutes_to_time_str(aft_start),
                end_time=_minutes_to_time_str(aft_end),
                duration_minutes=aft_end - aft_start,
                location_name=area,
                currency=constraints.budget_currency,
                travel_from_prev_duration_minutes=20,
                metadata={
                    "geographic_zone": area,
                    "travel_mode": "local_transport",
                    "is_approximate_travel": True,
                    "is_free_assumption": True,
                    "image_search_url": BookingLinkBuilder.google_images_search_url(
                        aft_title, destination=destination
                    ),
                },
            )
        )
        return activities, aft_end, order + 1

    def build_full_plan(
        self,
        attractions: list[AttractionCandidate],
        constraints: PlanningConstraints,
    ) -> ItineraryPlan:
        """Partition attractions & excursions across days cleanly."""
        num_days = max(1, constraints.days_count)
        max_per_day = _pace_capacity(constraints.pace)

        geo_items = [
            GeoLocation(
                id=c.id,
                name=c.name,
                latitude=c.latitude,
                longitude=c.longitude,
                zone=c.geographic_zone,
                is_excursion=c.is_day_trip,
                metadata={"candidate": c},
            )
            for c in attractions
        ]

        # If we have fewer city attractions than days, target <= 2 per day so days stay well-spread
        city_count = sum(1 for item in geo_items if not item.is_excursion)
        excursion_count = sum(1 for item in geo_items if item.is_excursion)
        city_days_avail = max(1, num_days - excursion_count)
        effective_cap = (
            min(max_per_day, max(1, (city_count + city_days_avail - 1) // city_days_avail))
            if city_count > 0
            else max_per_day
        )

        clusters = GeographicPlanner.group_and_sequence(
            geo_items,
            num_days,
            max_per_city_day=effective_cap,
        )

        # Assign clusters to day buckets cleanly without overloading Day 1
        city_clusters = [c for c in clusters if not c.is_excursion]
        excursion_clusters = [c for c in clusters if c.is_excursion]

        day_buckets: list[list[AttractionCandidate]] = [[] for _ in range(num_days)]

        # Place excursion clusters on middle days (avoid Day 1 & Day N when >2 days)
        available_excursion_days = (
            list(range(1, num_days - 1)) if num_days >= 3 else list(range(num_days))
        )
        used_excursion_days: set[int] = set()
        for idx, ex_cluster in enumerate(excursion_clusters):
            if not available_excursion_days:
                break
            target_day = available_excursion_days[idx % len(available_excursion_days)]
            while target_day in used_excursion_days and len(used_excursion_days) < num_days:
                target_day = (target_day + 1) % num_days
            used_excursion_days.add(target_day)
            for it in ex_cluster.items:
                cand = it.metadata.get("candidate")
                if isinstance(cand, AttractionCandidate):
                    day_buckets[target_day].append(cand)

        # Place city clusters onto remaining open days sequentially (not all on Day 1!)
        open_city_days = [d for d in range(num_days) if d not in used_excursion_days]
        if not open_city_days:
            open_city_days = list(range(num_days))

        for idx, city_cluster in enumerate(city_clusters):
            target_day = open_city_days[idx % len(open_city_days)]
            for it in city_cluster.items:
                cand = it.metadata.get("candidate")
                if isinstance(cand, AttractionCandidate):
                    # Respect daily cap unless forced by tiny trip duration
                    if len(day_buckets[target_day]) < max_per_day or num_days == 1:
                        day_buckets[target_day].append(cand)
                    else:
                        # Overflow to lightest open day
                        lightest = min(open_city_days, key=lambda d: len(day_buckets[d]))
                        day_buckets[lightest].append(cand)

        planned_days: list[PlannedDay] = []
        base_date = constraints.start_date
        for d_num in range(1, num_days + 1):
            day_date = (base_date + dt.timedelta(days=d_num - 1)) if base_date else None
            planned_days.append(
                self.build_day_schedule(
                    day_number=d_num,
                    day_date=day_date,
                    attractions=day_buckets[d_num - 1],
                    constraints=constraints,
                )
            )

        planned_days = _deduplicate_activity_images(planned_days)

        title = f"{constraints.destination} {num_days}-Day Itinerary"
        desc = (
            f"Practical {num_days}-day travel plan for {constraints.destination} organized by "
            "geographic zone, realistic travel times, and balanced daily pacing."
        )
        return ItineraryPlan(
            title=title,
            description=desc,
            days=planned_days,
            total_cost=None,
            currency=constraints.budget_currency,
            metadata={"pace": constraints.pace, "travellers": constraints.travellers},
        )

    def _calc_transit(
        self,
        lat1: float | None,
        lon1: float | None,
        lat2: float | None,
        lon2: float | None,
        *,
        prev_zone: str | None = None,
        next_zone: str | None = None,
    ) -> tuple[int, float | None, str, str]:
        """Calculate conservative transit duration, distance, mode, and uncertainty note."""
        if lat1 is not None and lon1 is not None and lat2 is not None and lon2 is not None:
            dist = DistanceCalculator.haversine_distance(lat1, lon1, lat2, lon2)
            if dist is not None:
                mode = (
                    TransportMode.WALKING
                    if dist <= 1.2
                    else (
                        TransportMode.INTERCITY if dist >= 25.0 else TransportMode.PUBLIC_TRANSPORT
                    )
                )
                est = self.travel_estimator.estimate(lat1, lon1, lat2, lon2, mode=mode)
                if est:
                    return est.duration_minutes, round(dist, 2), est.mode.value, est.disclaimer

        zone_est = self.travel_estimator.estimate_zone_transfer(
            origin_zone=prev_zone,
            dest_zone=next_zone,
            is_excursion=False,
        )
        return zone_est.duration_minutes, None, zone_est.mode.value, zone_est.disclaimer

    def _candidate_to_activity(
        self,
        cand: AttractionCandidate,
        *,
        order_index: int,
        start_mins: int,
        end_mins: int,
        duration_mins: int,
        destination: str,
        is_excursion: bool = False,
        transit_mins: int | None = None,
        dist_km: float | None = None,
        travel_mode: str | None = None,
        travel_disclaimer: str | None = None,
    ) -> ScheduledActivity:
        meta: dict[str, Any] = {
            "candidate_id": cand.id,
            "category": cand.category,
            "selection_state": cand.selection_state,
            "match_reasons": cand.match_reasons,
            "geographic_zone": cand.geographic_zone,
            "opening_hours": cand.opening_hours,
            "opening_hours_verified": bool(cand.opening_hours),
            "is_excursion": is_excursion or cand.is_day_trip,
            "confidence_status": cand.confidence_status,
            "booking_links": cand.booking_links,
            "image_search_url": cand.image_search_url
            or BookingLinkBuilder.google_images_search_url(cand.name, destination=destination),
        }
        if cand.image_url:
            meta["image_url"] = cand.image_url
            meta["image_source_name"] = cand.image_source_name
            meta["image_source_url"] = cand.image_source_url
            meta["image_source_domain"] = cand.image_source_domain
            meta["image_alt_text"] = cand.image_alt_text
            meta["image_attribution"] = cand.image_attribution
            meta["image_license"] = cand.image_license
            meta["image_license_url"] = cand.image_license_url
            meta["image_reuse_status"] = cand.image_reuse_status
        if cand.rating is not None:
            meta["rating"] = cand.rating
        if cand.review_count is not None:
            meta["review_count"] = cand.review_count
        if travel_mode:
            meta["travel_mode"] = travel_mode
            meta["is_approximate_travel"] = True
        if travel_disclaimer:
            meta["travel_disclaimer"] = travel_disclaimer

        return ScheduledActivity(
            order_index=order_index,
            title=cand.name,
            description=cand.description,
            activity_type="attraction",
            start_time=_minutes_to_time_str(start_mins),
            end_time=_minutes_to_time_str(end_mins),
            duration_minutes=duration_mins,
            location_name=cand.geographic_zone or cand.location_name or cand.name,
            latitude=cand.latitude,
            longitude=cand.longitude,
            cost_amount=cand.cost_estimate,
            currency=cand.currency,
            source_evidence_ids=cand.source_ids,
            travel_from_prev_duration_minutes=transit_mins,
            travel_from_prev_distance_km=dist_km,
            metadata=meta,
        )

    def _pick_restaurant(
        self,
        restaurants: list[dict[str, Any]],
        day_number: int,
        meal_type: str,
        zone: str | None,
    ) -> dict[str, Any] | None:
        if not restaurants:
            return None
        zone_low = (zone or "").lower()
        matching = [
            r
            for r in restaurants
            if not zone_low
            or zone_low in str(r.get("geographic_zone") or r.get("area") or "").lower()
        ]
        pool = matching or restaurants
        # Offset lunch vs dinner deterministically so same restaurant never appears twice in a day
        offset = (day_number - 1) * 2 + (1 if meal_type == "dinner" else 0)
        return pool[offset % len(pool)]

    def _make_meal_activity(
        self,
        *,
        order_index: int,
        meal_type: str,
        start_mins: int,
        end_mins: int,
        area: str,
        destination: str,
        currency: str,
        restaurant: dict[str, Any] | None,
        transit_mins: int,
    ) -> ScheduledActivity:
        if restaurant:
            name = str(restaurant.get("name") or "")
            cuisine = str(restaurant.get("cuisine") or "Local Cuisine")
            rest_area = str(restaurant.get("area") or area)
            title = f"{'Lunch' if meal_type == 'lunch' else 'Dinner'}: {name}"
            desc = str(restaurant.get("description") or "") or f"Enjoy {cuisine} in {rest_area}."
            raw_amt = restaurant.get("price_amount")
            rest_curr = str(restaurant.get("price_currency") or currency)
            cost = (
                float(raw_amt)
                if isinstance(raw_amt, (int, float)) and rest_curr.upper() == currency.upper()
                else None
            )
            booking_links = list(restaurant.get("booking_links") or [])
            img_meta = restaurant.get("image") or {}
            source_ids = list(restaurant.get("source_ids") or [])
        else:
            title = (
                f"{'Midday Lunch Break' if meal_type == 'lunch' else 'Evening Dinner'} in {area}"
            )
            desc = (
                f"Relaxed {'lunch' if meal_type == 'lunch' else 'dinner'} "
                f"exploring local eateries in {area}."
            )
            cost = None
            booking_links = []
            img_meta = {}
            source_ids = []

        return ScheduledActivity(
            order_index=order_index,
            title=title,
            description=desc,
            activity_type="meal",
            start_time=_minutes_to_time_str(start_mins),
            end_time=_minutes_to_time_str(end_mins),
            duration_minutes=end_mins - start_mins,
            location_name=area,
            cost_amount=cost,
            currency=currency,
            source_evidence_ids=source_ids,
            travel_from_prev_duration_minutes=transit_mins,
            metadata={
                "is_meal": True,
                "meal_type": meal_type,
                "geographic_zone": area,
                "booking_links": booking_links,
                "image_url": img_meta.get("image_url"),
                "image_search_url": img_meta.get("image_search_url")
                or BookingLinkBuilder.google_images_search_url(title, destination=destination),
                "image_source_name": img_meta.get("source_name"),
                "image_source_url": img_meta.get("source_url"),
                "image_source_domain": img_meta.get("source_domain"),
                "image_alt_text": img_meta.get("alt_text"),
                "image_attribution": img_meta.get("attribution"),
                "image_license": img_meta.get("license"),
                "image_license_url": img_meta.get("license_url"),
                "image_reuse_status": img_meta.get("reuse_status"),
            },
        )

    def _generate_day_title(
        self,
        *,
        day_number: int,
        attractions: list[AttractionCandidate],
        area: str,
        destination: str,
        is_arrival_day: bool,
        is_departure_day: bool,
        interests: list[str],
    ) -> tuple[str, str]:
        if is_departure_day and not attractions:
            return f"Local Markets & Departure ({destination})", "Departure & Shopping"
        if not attractions:
            interest_label = (
                interests[(day_number - 1) % len(interests)].title()
                if interests
                else "Local Culture"
            )
            return f"{area} Leisure & {interest_label}", f"{interest_label} & Rest"
        first = attractions[0].name
        prefix = "Arrival & " if is_arrival_day else ""
        if len(attractions) == 1:
            return f"{prefix}{first} ({area})", area
        return f"{prefix}{area}: {first} & Surroundings", area
