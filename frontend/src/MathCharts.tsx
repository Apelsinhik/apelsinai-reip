import { themedChart, useVisualTheme } from "./analytic-theme";
import { useEffect, useRef } from "react";
import { BarChart, LineChart } from "echarts/charts";
import {
  GridComponent,
  LegendComponent,
  TooltipComponent,
} from "echarts/components";
import { init, use, type EChartsCoreOption } from "echarts/core";
import { CanvasRenderer } from "echarts/renderers";

use([
  BarChart,
  LineChart,
  GridComponent,
  LegendComponent,
  TooltipComponent,
  CanvasRenderer,
]);

export function MathChart({
  title,
  options,
}: {
  title: string;
  options: EChartsCoreOption;
}) {
  const element = useRef<HTMLDivElement>(null);
  const theme = useVisualTheme();
  useEffect(() => {
    if (!element.current) return;
    const chart = init(element.current);
    chart.setOption(
      themedChart({
        tooltip: { trigger: "axis", renderMode: "richText" },
        grid: { left: 75, top: 42, right: 32, bottom: 58 },
        ...options,
      }),
    );
    const observer = new ResizeObserver(() => chart.resize());
    observer.observe(element.current);
    return () => {
      observer.disconnect();
      chart.dispose();
    };
  }, [options, theme]);
  return (
    <div
      className="chart studio-plot"
      ref={element}
      role="img"
      aria-label={title}
    />
  );
}
