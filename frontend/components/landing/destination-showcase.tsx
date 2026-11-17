import { ArrowUpRight } from 'lucide-react';

const destinations = [
  {
    name: 'Bali',
    country: 'Indonesia',
    description: 'Tropical escapes and slow living',
    image:
      'https://images.unsplash.com/photo-1577717903315-1691ae25ab3f?q=80&w=2070',
    tag: 'Beaches & nature',
  },
  {
    name: 'Swiss Alps',
    country: 'Switzerland',
    description: 'Mountain views and outdoor adventures',
    image:
      'https://images.unsplash.com/photo-1527668752968-14dc70a27c95?q=80&w=1170',
    tag: 'Adventure',
  },
  {
    name: 'Kyoto',
    country: 'Japan',
    description: 'Culture, traditions, and quiet streets',
    image:
      'https://images.unsplash.com/photo-1493976040374-85c8e12f0c0e?q=80&w=2070',
    tag: 'Culture',
  },
];

export function DestinationShowcase() {
  return (
    <section id="destinations" className="section-spacing">
      <div className="container-shell">
        <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
          <div>
            <p className="eyebrow">A LITTLE INSPIRATION</p>
            <h2 className="section-title mt-3">
              Somewhere worth dreaming about.
            </h2>
            <p className="section-description">
              Need inspiration? Start with a destination and make it your own.
            </p>
          </div>

          <a href="#start-planning" className="text-link">
            Plan a trip <ArrowUpRight size={16} />
          </a>
        </div>

        <div className="mt-10 grid gap-6 md:grid-cols-3">
          {destinations.map((destination) => (
            <article key={destination.name} className="destination-card">
              <div
                className="destination-image"
                style={{ backgroundImage: `url("${destination.image}")` }}
                role="img"
                aria-label={`${destination.name}, ${destination.country}`}
              >
                <span className="destination-tag">{destination.tag}</span>
              </div>

              <div className="flex items-start justify-between gap-3 pt-4">
                <div>
                  <h3 className="text-lg font-semibold">{destination.name}</h3>
                  <p className="text-muted-foreground text-sm">
                    {destination.country}
                  </p>
                  <p className="text-muted-foreground mt-2 text-sm">
                    {destination.description}
                  </p>
                </div>

                <a
                  href="#start-planning"
                  aria-label={`Plan a trip to ${destination.name}`}
                  className="icon-button"
                >
                  <ArrowUpRight size={18} />
                </a>
              </div>
            </article>
          ))}
        </div>
      </div>
    </section>
  );
}
