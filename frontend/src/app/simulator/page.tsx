import { SimulatorForm } from "@/components/simulator-form";
import { PageHeader } from "@/components/ui";

export default function SimulatorPage() {
  return (
    <>
      <PageHeader
        title="Transaction simulator"
        subtitle="Describe a payment and see how the production model scores it, whether it would be alerted, and why"
      />
      <SimulatorForm />
    </>
  );
}
