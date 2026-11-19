'use client';

import type {
  ResearchAccommodation,
  ResearchAttraction,
  ResearchBudget,
  ResearchLocalExperience,
  ResearchPracticalInfo,
  ResearchResult,
  ResearchSource,
  ResearchTransportation,
} from '@/features/trip-creation/types/trip-profile';
import {
  formatResearchMoney,
} from '@/features/trip-creation/services/research-mapping';
import {
  Alert,
  AlertDescription,
  AlertTitle,
} from '@/components/ui/alert';
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/ui/card';
import { MessageSources } from './message-sources';
import { Badge } from '@/components/ui/badge';
import {
  Accordion,
  AccordionContent,
  AccordionItem,
  AccordionTrigger,
} from '@/components/ui/accordion';
import {
  Item,
  ItemContent,
  ItemDescription,
  ItemGroup,
  ItemMedia,
  ItemTitle,
} from '@/components/ui/item';
import {
  BedDouble,
  Clock,
  Info,
  MapPin,
  PlaneTakeoff,
  Sparkles,
  Wallet,
} from 'lucide-react';

interface ResearchResultsProps {
  result: ResearchResult;
}

function SectionTitle({ children }: { children: React.ReactNode }) {
  return <h3 className="text-foreground text-sm font-semibold">{children}</h3>;
}

function Attractions({ attractions }: { attractions: ResearchAttraction[] }) {
  if (attractions.length === 0) {
    return null;
  }

  return (
    <section className="flex flex-col gap-2">
      <SectionTitle>Attractions and experiences</SectionTitle>
      <ItemGroup>
        {attractions.map((attraction) => (
          <Item key={attraction.name} variant="outline" className="items-start">
            <ItemContent>
              <ItemTitle>{attraction.name}</ItemTitle>
              <ItemDescription className="line-clamp-none">
                {attraction.description}
              </ItemDescription>
              <div className="text-muted-foreground mt-1 flex flex-wrap gap-x-3 gap-y-1 text-xs">
                {attraction.location && (
                  <span className="inline-flex items-center gap-1">
                    <MapPin className="size-3" />
                    {attraction.location}
                  </span>
                )}
                {attraction.estimatedDuration && (
                  <span className="inline-flex items-center gap-1">
                    <Clock className="size-3" />
                    {attraction.estimatedDuration}
                  </span>
                )}
                {attraction.bestTime && <span>{attraction.bestTime}</span>}
              </div>
              {attraction.priceNote && (
                <p className="text-muted-foreground text-xs">{attraction.priceNote}</p>
              )}
            </ItemContent>
            <Badge variant="outline">{attraction.category}</Badge>
          </Item>
        ))}
      </ItemGroup>
    </section>
  );
}

function LocalExperiences({
  experiences,
}: {
  experiences: ResearchLocalExperience[];
}) {
  if (experiences.length === 0) {
    return null;
  }

  return (
    <section className="flex flex-col gap-2">
      <SectionTitle>Local experiences</SectionTitle>
      <ItemGroup>
        {experiences.map((experience) => (
          <Item
            key={experience.name}
            variant="outline"
            className="items-start"
          >
            <ItemContent>
              <ItemTitle>{experience.name}</ItemTitle>
              <ItemDescription className="line-clamp-none">
                {experience.description}
              </ItemDescription>
              <div className="text-muted-foreground mt-1 flex flex-wrap gap-x-3 gap-y-1 text-xs">
                {experience.bestFor && (
                  <span>Best for {experience.bestFor}</span>
                )}
                {experience.priceNote && <span>{experience.priceNote}</span>}
              </div>
            </ItemContent>
            <Badge variant="outline">{experience.category}</Badge>
          </Item>
        ))}
      </ItemGroup>
    </section>
  );
}

function Budget({ budget }: { budget: ResearchBudget }) {
  const total = formatResearchMoney(budget.totalEstimate, budget.currency);
  const perPerson = formatResearchMoney(
    budget.perPersonEstimate,
    budget.currency
  );
  const stated = budget.statedBudget
    ? formatResearchMoney(budget.statedBudget.amount, budget.statedBudget.currency)
    : null;

  return (
    <section className="flex flex-col gap-2">
      <SectionTitle>Estimated budget</SectionTitle>
      <div className="grid gap-2 sm:grid-cols-2">
        <Item variant="muted">
          <ItemMedia variant="icon">
            <Wallet />
          </ItemMedia>
          <ItemContent>
            <ItemTitle>Total estimate</ItemTitle>
            <ItemDescription className="text-foreground text-base font-semibold">
              {total ?? 'Not verified'}
            </ItemDescription>
          </ItemContent>
        </Item>
        <Item variant="muted">
          <ItemMedia variant="icon">
            <Wallet />
          </ItemMedia>
          <ItemContent>
            <ItemTitle>Per person</ItemTitle>
            <ItemDescription className="text-foreground text-base font-semibold">
              {perPerson ?? 'Not verified'}
            </ItemDescription>
          </ItemContent>
        </Item>
      </div>

      {stated && (
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span className="text-muted-foreground">Your budget: {stated}</span>
          {budget.withinBudget === true && (
            <Badge variant="secondary">Within budget</Badge>
          )}
          {budget.withinBudget === false && (
            <Badge variant="destructive">Above budget</Badge>
          )}
        </div>
      )}

      {budget.breakdown.length > 0 && (
        <ItemGroup className="gap-2">
          {budget.breakdown.map((item) => (
            <Item key={item.category} variant="outline" size="sm">
              <ItemContent>
                <ItemTitle>{item.category}</ItemTitle>
                {item.note && <ItemDescription>{item.note}</ItemDescription>}
              </ItemContent>
              <span className="text-sm font-medium">
                {formatResearchMoney(item.amount, budget.currency) ?? '—'}
              </span>
            </Item>
          ))}
        </ItemGroup>
      )}

      {budget.notes.length > 0 && (
        <ul className="text-muted-foreground list-disc space-y-1 pl-4 text-xs">
          {budget.notes.map((note) => (
            <li key={note}>{note}</li>
          ))}
        </ul>
      )}
    </section>
  );
}

function Transportation({ transportation }: { transportation: ResearchTransportation }) {
  return (
    <div className="flex flex-col gap-3">
      <p className="text-muted-foreground leading-6">{transportation.overview}</p>
      {transportation.options.length > 0 && (
        <ItemGroup className="gap-2">
          {transportation.options.map((option) => (
            <Item key={option.mode} variant="outline" size="sm">
              <ItemMedia variant="icon">
                <PlaneTakeoff />
              </ItemMedia>
              <ItemContent>
                <ItemTitle>{option.mode}</ItemTitle>
                <ItemDescription className="line-clamp-none">
                  {option.description}
                </ItemDescription>
                {option.costEstimate && (
                  <p className="text-muted-foreground text-xs">{option.costEstimate}</p>
                )}
                {option.tips && (
                  <p className="text-muted-foreground text-xs">{option.tips}</p>
                )}
              </ItemContent>
            </Item>
          ))}
        </ItemGroup>
      )}
    </div>
  );
}

function Accommodation({ accommodation }: { accommodation: ResearchAccommodation }) {
  return (
    <div className="flex flex-col gap-3">
      <p className="text-muted-foreground leading-6">{accommodation.overview}</p>
      {accommodation.areas.length > 0 && (
        <ItemGroup className="gap-2">
          {accommodation.areas.map((area) => (
            <Item key={area.name} variant="outline" size="sm">
              <ItemMedia variant="icon">
                <BedDouble />
              </ItemMedia>
              <ItemContent>
                <ItemTitle>{area.name}</ItemTitle>
                <ItemDescription className="line-clamp-none">
                  {area.description}
                </ItemDescription>
                {area.priceRange && (
                  <p className="text-muted-foreground text-xs">{area.priceRange}</p>
                )}
                {area.bestFor && (
                  <p className="text-muted-foreground text-xs">Best for {area.bestFor}</p>
                )}
              </ItemContent>
            </Item>
          ))}
        </ItemGroup>
      )}
    </div>
  );
}

const PRACTICAL_FIELDS: Array<[keyof ResearchPracticalInfo, string]> = [
  ['visa', 'Visa and entry'],
  ['safety', 'Safety'],
  ['health', 'Health'],
  ['money', 'Money'],
  ['connectivity', 'Connectivity'],
  ['localCustoms', 'Local customs'],
  ['bestTimeToVisit', 'Best time to visit'],
  ['packing', 'What to pack'],
];

function PracticalInfo({ info }: { info: ResearchPracticalInfo }) {
  const entries = PRACTICAL_FIELDS.flatMap(([key, label]) => {
    const value = info[key];
    return typeof value === 'string' && value.trim()
      ? [{ label, value }]
      : [];
  });

  if (entries.length === 0) {
    return null;
  }

  return (
    <ItemGroup className="gap-2">
      {entries.map((entry) => (
        <Item key={entry.label} variant="outline" size="sm">
          <ItemContent>
            <ItemTitle>{entry.label}</ItemTitle>
            <ItemDescription className="line-clamp-none">
              {entry.value}
            </ItemDescription>
          </ItemContent>
        </Item>
      ))}
    </ItemGroup>
  );
}

function Sources({ sources }: { sources: ResearchSource[] }) {
  if (sources.length === 0) {
    return null;
  }

  return (
    <section className="flex flex-col gap-2">
      <SectionTitle>Sources</SectionTitle>
      <MessageSources sources={sources} defaultOpen={false} />
    </section>
  );
}

export function ResearchResults({ result }: ResearchResultsProps) {
  return (
    <Card className="w-full max-w-2xl">
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Sparkles className="text-accent" />
          Research for {result.destination}
        </CardTitle>
        <CardDescription className="leading-6">{result.overview}</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-5">
        {result.synthesisStatus === 'incomplete' && (
          <Alert className="w-full">
            <AlertTitle>Partial research results</AlertTitle>
            <AlertDescription>
              Some categories could not be synthesized because the AI provider was temporarily unavailable. Available evidence and sources are shown below.
            </AlertDescription>
          </Alert>
        )}

        {result.highlights.length > 0 && (
          <div className="flex flex-wrap gap-1.5">
            {result.highlights.map((highlight) => (
              <Badge key={highlight} variant="secondary">
                {highlight}
              </Badge>
            ))}
          </div>
        )}

        {result.insights.length > 0 && (
          <section className="flex flex-col gap-2">
            <SectionTitle>Destination insights</SectionTitle>
            <ItemGroup className="gap-2">
              {result.insights.map((insight) => (
                <Item key={insight.title} variant="outline" size="sm">
                  <ItemMedia variant="icon">
                    <Info />
                  </ItemMedia>
                  <ItemContent>
                    <ItemTitle>{insight.title}</ItemTitle>
                    <ItemDescription className="line-clamp-none">
                      {insight.detail}
                    </ItemDescription>
                  </ItemContent>
                </Item>
              ))}
            </ItemGroup>
          </section>
        )}

        <Attractions attractions={result.attractions} />
        <LocalExperiences experiences={result.localExperiences} />
        <Budget budget={result.budget} />

        <Accordion>
          <AccordionItem value="transportation">
            <AccordionTrigger>
              <span className="flex items-center gap-2">
                <PlaneTakeoff className="text-muted-foreground size-4" />
                Getting around
              </span>
            </AccordionTrigger>
            <AccordionContent>
              <Transportation transportation={result.transportation} />
            </AccordionContent>
          </AccordionItem>
          <AccordionItem value="accommodation">
            <AccordionTrigger>
              <span className="flex items-center gap-2">
                <BedDouble className="text-muted-foreground size-4" />
                Where to stay
              </span>
            </AccordionTrigger>
            <AccordionContent>
              <Accommodation accommodation={result.accommodation} />
            </AccordionContent>
          </AccordionItem>
          <AccordionItem value="practical-info">
            <AccordionTrigger>
              <span className="flex items-center gap-2">
                <Info className="text-muted-foreground size-4" />
                Practical information
              </span>
            </AccordionTrigger>
            <AccordionContent>
              <PracticalInfo info={result.practicalInfo} />
            </AccordionContent>
          </AccordionItem>
        </Accordion>

        <Sources sources={result.sources} />

        <p className="text-muted-foreground text-xs">{result.pricingDisclaimer}</p>
      </CardContent>
    </Card>
  );
}

export {
  Accommodation as ResearchAccommodation,
  Attractions as ResearchAttractions,
  Budget as ResearchBudgetSummary,
  LocalExperiences as ResearchLocalExperiences,
  PracticalInfo as ResearchPracticalInfo,
  Sources as ResearchSources,
  Transportation as ResearchTransportation,
};
