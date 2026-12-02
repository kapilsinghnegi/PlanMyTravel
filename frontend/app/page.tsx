import { Navbar } from '@/components/layout/navbar';
import { Footer } from '@/components/layout/footer';
import { HeroSection } from '@/components/landing/hero';
import { ProductPreview } from '@/components/landing/product-preview';
import { DestinationShowcase } from '@/components/landing/destination-showcase';
import { HowItWorks } from '@/components/landing/how-it-works';
import { FeatureSection } from '@/components/landing/features';
import { EvidenceTrustSection } from '@/components/landing/evidence-trust';
import { FinalCtaSection } from '@/components/landing/final-cta';

export default function Home() {
  return (
    <>
      <Navbar />
      <main>
        <HeroSection />
        <ProductPreview />
        <DestinationShowcase />
        <HowItWorks />
        <FeatureSection />
        <EvidenceTrustSection />
        <FinalCtaSection />
      </main>
      <Footer />
    </>
  );
}
