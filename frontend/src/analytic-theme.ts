import { useEffect, useState } from "react";
import type { EChartsCoreOption } from "echarts/core";

export const seriesSymbols = [
  "circle",
  "rect",
  "triangle",
  "diamond",
  "pin",
  "roundRect",
];

export function useVisualTheme() {
  const root = document.documentElement;
  const [theme, setTheme] = useState(root.dataset.theme);
  useEffect(() => {
    const read = () => setTheme(root.dataset.theme);
    const observer = new MutationObserver(read);
    observer.observe(root, {
      attributes: true,
      attributeFilter: ["data-theme"],
    });
    read();
    return () => observer.disconnect();
  }, [root]);
  return theme;
}

export function analyticalColors() {
  const css = getComputedStyle(document.documentElement);
  const value = (name: string) => css.getPropertyValue("--" + name).trim();
  const scale = (role: string, count: number) =>
    Array.from({ length: count }, (_, i) =>
      value("viz-" + role + "-" + (i + 1)),
    );
  return {
    canvas: value("canvas"),
    surface: value("surface"),
    raised: value("raised"),
    axis: value("viz-axis"),
    grid: value("viz-grid"),
    legend: value("viz-legend"),
    outline: value("viz-outline"),
    noData: value("viz-no-data"),
    missingInk: value("viz-no-data-text"),
    tooltip: value("viz-tooltip"),
    tooltipText: value("viz-tooltip-text"),
    selected: value("viz-selected"),
    highlighted: value("viz-highlight"),
    comparison: value("viz-comparison"),
    positive: value("viz-positive"),
    negative: value("viz-negative"),
    categorical: scale("category", 6),
    sequential: scale("sequence", 5),
    diverging: scale("diverge", 5),
    font: value("font-family"),
  };
}

type Option = Record<string, unknown>;

function options(value: unknown): Option {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? (value as Option)
    : {};
}

export function themedChart(input: EChartsCoreOption): EChartsCoreOption {
  const colors = analyticalColors();
  function axis(value: unknown): unknown {
    if (Array.isArray(value)) return value.map(axis);
    const source = options(value);
    return {
      ...source,
      axisLabel: { color: colors.axis, ...options(source.axisLabel) },
      nameTextStyle: { color: colors.axis, ...options(source.nameTextStyle) },
      axisLine: {
        ...options(source.axisLine),
        lineStyle: {
          color: colors.axis,
          ...options(options(source.axisLine).lineStyle),
        },
      },
      splitLine: {
        ...options(source.splitLine),
        lineStyle: {
          color: colors.grid,
          ...options(options(source.splitLine).lineStyle),
        },
      },
    };
  }
  return {
    animation: false,
    backgroundColor: "transparent",
    color: colors.categorical,
    textStyle: { color: colors.legend, fontFamily: colors.font },
    ...input,
    ...(input.xAxis === undefined ? {} : { xAxis: axis(input.xAxis) }),
    ...(input.yAxis === undefined ? {} : { yAxis: axis(input.yAxis) }),
    ...(input.legend === undefined
      ? {}
      : {
          legend: {
            ...options(input.legend),
            textStyle: {
              color: colors.legend,
              ...options(options(input.legend).textStyle),
            },
          },
        }),
    tooltip: {
      trigger: "axis",
      renderMode: "richText",
      backgroundColor: colors.tooltip,
      borderColor: colors.outline,
      textStyle: { color: colors.tooltipText },
      ...options(input.tooltip),
    },
  };
}
