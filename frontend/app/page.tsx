import { Navbar } from '@/components/layout/navbar';
import { Footer } from '@/components/layout/footer';
import { HeroSection } from '@/components/landing/hero';
import { DestinationShowcase } from '@/components/landing/destination-showcase';
import { HowItWorks } from '@/components/landing/how-it-works';
import { FeatureSection } from '@/components/landing/features';

export default function Home() {
  return (
    <>
      <Navbar />
      <main>
        <HeroSection />
        <DestinationShowcase />
        <HowItWorks />
        <FeatureSection />
      </main>
      <Footer />
    </>
  );
}
