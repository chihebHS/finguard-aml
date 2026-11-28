import { PageHeader } from "@/components/ui";
import { UploadForm } from "@/components/upload-form";

export default function UploadPage() {
  return (
    <>
      <PageHeader
        title="Import transactions"
        subtitle="Check a file against the data contract (types, required fields, allowed values, circuit breaker), then ingest it into Bronze"
      />
      <UploadForm />
    </>
  );
}
