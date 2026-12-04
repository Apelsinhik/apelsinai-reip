import { themedChart, useVisualTheme } from "./analytic-theme";
import { useCallback, useEffect, useRef, useState } from "react";
import { init, use } from "echarts/core";
import { BarChart } from "echarts/charts";
import { GridComponent, TooltipComponent } from "echarts/components";
import { CanvasRenderer } from "echarts/renderers";
import { DataTable, DataView, Metrics, Panel, useApi } from "./data-ui";
import { fieldLabel, PropertyFilter, valueLabel } from "./property-ui";
import {
  number,
  offerPrice,
  research,
  type Bin,
  type PropertyType,
} from "./research";

use([BarChart, GridComponent, TooltipComponent, CanvasRenderer]);

function Distribution({ title, bins }: { title: string; bins: Bin[] }) {
  const surface = useRef<HTMLDivElement>(null);
  const theme = useVisualTheme();
  useEffect(() => {
    if (!surface.current) return;
    const chart = init(surface.current);
    chart.setOption(
      themedChart({
        tooltip: { trigger: "axis", renderMode: "richText" },
        grid: { top: 18, right: 12, bottom: 45, left: 45 },
        xAxis: {
          type: "category",
          data: bins.map(({ label }) => label),
          axisLabel: { rotate: bins.length > 5 ? 27 : 0, hideOverlap: true },
          axisTick: { alignWithLabel: true },
        },
        yAxis: { type: "value", minInterval: 1 },
        series: [
          {
            type: "bar",
            data: bins.map(({ count }) => count),
            itemStyle: { borderRadius: [4, 4, 0, 0] },
            barMaxWidth: 42,
          },
        ],
      }),
    );
    const observer = new ResizeObserver(() => chart.resize());
    observer.observe(surface.current);
    return () => {
      observer.disconnect();
      chart.dispose();
    };
  }, [bins, theme]);

  return (
    <Panel title={title}>
      {bins.length > 0 ? (
        <>
          <div className="chart" aria-hidden="true" ref={surface} />
          <details className="expand">
            <summary>Данные графика</summary>
            <DataTable title={title} columns={["Группа", "Записи"]}>
              {bins.map(({ label, count }) => (
                <tr key={label}>
                  <th scope="row">{label}</th>
                  <td className="numeric">{number.format(count)}</td>
                </tr>
              ))}
            </DataTable>
          </details>
        </>
      ) : (
        <p className="notice">Нет записей для распределения.</p>
      )}
    </Panel>
  );
}

export default function MarketAnalytics({ version }: { version: string }) {
  const [type, setType] = useState<PropertyType | "">("");
  const load = useCallback(
    (signal: AbortSignal) =>
      research.analytics(version, signal, type || undefined),
    [version, type],
  );
  const result = useApi(`${version}:${type}`, load);

  return (
    <div className="data-stack">
      <Panel title="Сегмент рынка">
        <PropertyFilter value={type} onChange={setType} />
      </Panel>
      <DataView result={result}>
        {(metrics) => (
          <>
            <Metrics
              items={[
                { label: "Записи в расчёте", value: metrics.count },
                {
                  label: "Средняя цена предложения",
                  value: offerPrice(metrics.mean_price, metrics.currency),
                },
                {
                  label: "Медианная цена предложения",
                  value: offerPrice(metrics.median_price, metrics.currency),
                },
                {
                  label:
                    metrics.property_type === "land_parcel"
                      ? "Средняя цена за сотку"
                      : "Средняя цена за м²",
                  value: offerPrice(
                    metrics.property_type === "land_parcel"
                      ? metrics.mean_price_per_sotka
                      : metrics.mean_price_per_m2,
                    metrics.currency,
                  ),
                },
                ...(metrics.property_type === "land_parcel"
                  ? [
                      {
                        label: "Медианная цена за сотку",
                        value: offerPrice(
                          metrics.median_price_per_sotka,
                          metrics.currency,
                        ),
                      },
                    ]
                  : []),
              ]}
            />
            <p className="notice">{metrics.population}</p>
            {metrics.count > 0 && metrics.area_distribution.length > 0 ? (
              <div className="chart-grid">
                <Distribution
                  title={`Распределение цен${metrics.currency ? `, ${metrics.currency}` : ""}`}
                  bins={metrics.price_distribution}
                />
                <Distribution
                  title={
                    metrics.property_type === "land_parcel"
                      ? "Распределение площадей, сотки"
                      : "Распределение площадей, м²"
                  }
                  bins={metrics.area_distribution}
                />
                {metrics.property_type !== "land_parcel" && (
                  <Distribution
                    title="Распределение по комнатности"
                    bins={metrics.rooms_distribution}
                  />
                )}
                {Object.entries(metrics.attributes).map(([key, bins]) => (
                  <Distribution
                    key={key}
                    title={
                      key === "land_area"
                        ? "Площади участков при домах, сотки"
                        : fieldLabel(key)
                    }
                    bins={bins.map((item) => ({
                      ...item,
                      label: valueLabel(item.label),
                    }))}
                  />
                ))}
              </div>
            ) : (
              metrics.count === 0 && (
                <p className="notice">
                  В этой версии нет подходящих записей для расчёта.
                </p>
              )
            )}
          </>
        )}
      </DataView>
    </div>
  );
}
