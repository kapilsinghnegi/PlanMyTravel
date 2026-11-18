'use client';

import type {
  ResearchResult,
  ResearchSource,
} from '@/features/trip-creation/types/trip-profile';
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/ui/card';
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
  ExternalLink,
  Info,
  PlaneTakeoff,
  Sparkles,
  Wallet,
} from 'lucide-react';

interface ResearchResultsProps {
  result: ResearchResult;
}

function Attractions({ result }: { result: ResearchResult }) {
  if (result.attractions.length === 0) {
    return null;
  }

  return (
    <section className="flex flex-col gap-2">
      <h3 className="text-foreground text-sm font-semibold">Top attractions</h3>
      <ItemGroup>
        {result.attractions.map((attraction) => (
          <Item key={attraction.name} variant="outline">
            <ItemContent>
              <ItemTitle>{attraction.name}</ItemTitle>
              <ItemDescription>{attraction.description}</ItemDescription>
            </ItemContent>
            <Badge variant="outline">{attraction.category}</Badge>
          </Item>
        ))}
      </ItemGroup>
    </section>
  );
}

function Sources({ sources }: { sources: ResearchSource[] }) {
  if (sources.length === 0) {
    return null;
  }

  return (
    <section className="flex flex-col gap-2">
      <h3 className="text-foreground text-sm font-semibold">Sources</h3>
      <ItemGroup>
        {sources.map((source) => (
          <Item
            key={source.url}
            variant="muted"
            render={
              <a
                href={source.url}
                target="_blank"
                rel="noopener noreferrer"
                aria-label={`${source.title} (opens in a new tab)`}
              />
            }
          >
            <ItemMedia variant="icon">
              <ExternalLink />
            </ItemMedia>
            <ItemContent>
              <ItemTitle>{source.title}</ItemTitle>
              <ItemDescription>{source.snippet}</ItemDescription>
            </ItemContent>
          </Item>
        ))}
      </ItemGroup>
    </section>
  );
}

export function ResearchResults({ result }: ResearchResultsProps) {
  const hasDetails =
    result.transportation ||
    result.accommodation ||
    result.practicalInfo;

  return (
    <Card className="w-full max-w-2xl">
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Sparkles className="text-accent" />
          Trip research
        </CardTitle>
        <CardDescription>
          Destination insights, options and costs at a glance.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-5">
        {result.destinationOverview && (
          <section className="flex flex-col gap-1">
            <h3 className="text-foreground text-sm font-semibold">
              Destination insights
            </h3>
            <p className="text-muted-foreground text-sm leading-6">
              {result.destinationOverview}
            </p>
          </section>
        )}

        <Attractions result={result} />

        {result.budgetEstimate && (
          <Item variant="muted">
            <ItemMedia variant="icon">
              <Wallet />
            </ItemMedia>
            <ItemContent>
              <ItemTitle>Estimated budget</ItemTitle>
              <ItemDescription className="line-clamp-none">
                {result.budgetEstimate}
              </ItemDescription>
            </ItemContent>
          </Item>
        )}

        {hasDetails && (
          <Accordion>
            {result.transportation && (
              <AccordionItem value="transportation">
                <AccordionTrigger>
                  <span className="flex items-center gap-2">
                    <PlaneTakeoff className="text-muted-foreground size-4" />
                    Transportation
                  </span>
                </AccordionTrigger>
                <AccordionContent>
                  <p className="text-muted-foreground leading-6">
                    {result.transportation}
                  </p>
                </AccordionContent>
              </AccordionItem>
            )}
            {result.accommodation && (
              <AccordionItem value="accommodation">
                <AccordionTrigger>
                  <span className="flex items-center gap-2">
                    <BedDouble className="text-muted-foreground size-4" />
                    Where to stay
                  </span>
                </AccordionTrigger>
                <AccordionContent>
                  <p className="text-muted-foreground leading-6">
                    {result.accommodation}
                  </p>
                </AccordionContent>
              </AccordionItem>
            )}
            {result.practicalInfo && (
              <AccordionItem value="practical-info">
                <AccordionTrigger>
                  <span className="flex items-center gap-2">
                    <Info className="text-muted-foreground size-4" />
                    Practical information
                  </span>
                </AccordionTrigger>
                <AccordionContent>
                  <p className="text-muted-foreground leading-6">
                    {result.practicalInfo}
                  </p>
                </AccordionContent>
              </AccordionItem>
            )}
          </Accordion>
        )}

        <Sources sources={result.sources} />
      </CardContent>
    </Card>
  );
}
