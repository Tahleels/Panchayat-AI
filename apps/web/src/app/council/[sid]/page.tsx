import { Suspense } from "react";

import { CouncilView } from "@/components/council/council-view";

export default function CouncilPage({ params }: PageProps<"/council/[sid]">) {
  return (
    <Suspense fallback={<div className="flex flex-1 items-center justify-center eyebrow">Opening the council…</div>}>
      <CouncilView params={params} />
    </Suspense>
  );
}
