import { Suspense } from "react";
import { Workbench, WorkbenchLoading, type Start } from "@/components/Workbench";
import { getExamples, getSchema } from "@/lib/api";

// Read on the server at each request, then streamed to the Workbench, which reads the
// promise with use().
async function loadStart(): Promise<Start> {
  const [schema, examples] = await Promise.all([getSchema(), getExamples()]);
  return { schema, examples };
}

export default function Page() {
  return (
    <Suspense fallback={<WorkbenchLoading />}>
      <Workbench start={loadStart()} />
    </Suspense>
  );
}
