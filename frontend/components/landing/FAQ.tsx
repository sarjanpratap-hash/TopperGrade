import { SectionHeading } from "./SectionHeading";
import { Accordion, AccordionItem } from "@/components/ui/accordion";
import { FAQS } from "./landing-data";

export function FAQ() {
  return (
    <section className="py-20 sm:py-28">
      <div className="mx-auto max-w-3xl px-4 sm:px-6 lg:px-8">
        <SectionHeading
          badge="FAQ"
          title="Frequently asked questions"
          subtitle="Everything you need to know before getting started."
          className="mb-12"
        />

        <Accordion defaultOpen={FAQS[0]?.id}>
          {FAQS.map((faq) => (
            <AccordionItem key={faq.id} id={faq.id} question={faq.q} answer={faq.a} />
          ))}
        </Accordion>
      </div>
    </section>
  );
}
