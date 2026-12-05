"use client";

// The Vega-Lite chart of the answer. vega-embed is loaded only when a chart is shown.
// `lit` is the row a figure of the explanation points to: its mark stands out.

import { useEffect, useRef, useState } from "react";
import type { VisualizationSpec } from "vega-embed";
import { presentSpec } from "@/lib/chart";
import styles from "./AnswerView.module.css";

type View = { signal: (name: string, value: unknown) => { runAsync: () => Promise<unknown> } };

type Props = {
  spec: Record<string, unknown>;
  label: string;
  lit: number | null;
  shape: string; // "bars", "columns", "line" or "points": how the marks are drawn in
};

export function VegaChart({ spec, label, lit, shape }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const view = useRef<View | null>(null);
  const litRow = useRef(lit);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    litRow.current = lit;
    void view.current?.signal("lit", lit ?? -1).runAsync();
  }, [lit]);

  useEffect(() => {
    let cancelled = false;
    let finalize: (() => void) | undefined;
    (async () => {
      try {
        const { default: embed } = await import("vega-embed");
        if (cancelled || !box.current) return;
        const result = await embed(box.current, presentSpec(spec) as VisualizationSpec, {
          actions: false,
          renderer: "svg",
          tooltip: { theme: "custom" },
        });
        if (cancelled) {
          result.finalize();
          return;
        }
        view.current = result.view;
        finalize = () => result.finalize();
        void result.view.signal("lit", litRow.current ?? -1).runAsync();
      } catch {
        if (!cancelled) setFailed(true);
      }
    })();
    return () => {
      cancelled = true;
      view.current = null;
      finalize?.();
    };
  }, [spec]);

  if (failed) {
    return <p className={styles.meta}>The chart could not be drawn. The Table tab has the same data.</p>;
  }
  return (
    <figure className={styles.chart} data-shape={shape}>
      <div ref={box} role="img" aria-label={label} />
    </figure>
  );
}
