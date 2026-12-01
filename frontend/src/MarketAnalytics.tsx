import { useCallback, useEffect, useRef } from "react";
import { init, use } from "echarts/core";
import { BarChart } from "echarts/charts";
import { GridComponent, TooltipComponent } from "echarts/components";
import { CanvasRenderer } from "echarts/renderers";
import { DataTable, DataView, Metrics, Panel, useApi } from "./data-ui";
import { currency, number, research, type Bin } from "./research";

use([BarChart, GridComponent, TooltipComponent, CanvasRenderer]);

function Distribution({ title, bins }: { title: string; bins: Bin[] }) {
  const surface = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!surface.current) return;
    const chart = init(surface.current);
    chart.setOption({
      animation: false,
      textStyle: {
        fontFamily: "Segoe UI, Arial, sans-serif",
        color: "#5d5f65",
      },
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
          itemStyle: { color: "#ad4215", borderRadius: [4, 4, 0, 0] },
          barMaxWidth: 42,
        },
      ],
    });
    const observer = new ResizeObserver(() => chart.resize());
    observer.observe(surface.current);
    return () => {
      observer.disconnect();
      chart.dispose();
    };
  }, [bins]);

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

const price = (value: number | null) =>
  value === null ? "—" : currency.format(value);

export default function MarketAnalytics({ version }: { version: string }) {
  const load = useCallback(
    (signal: AbortSignal) => research.analytics(version, signal),
    [version],
  );
  const result = useApi(version, load);

  return (
    <DataView result={result}>
      {(metrics) => (
        <>
          <Metrics
            items={[
              { label: "Записи в расчёте", value: metrics.count },
              {
                label: "Средняя цена предложения",
                value: price(metrics.mean_price),
              },
              {
                label: "Медианная цена предложения",
                value: price(metrics.median_price),
              },
              {
                label: "Средняя цена за м²",
                value: price(metrics.mean_price_per_m2),
              },
            ]}
          />
          <p className="notice">{metrics.population}</p>
          {metrics.count > 0 ? (
            <div className="chart-grid">
              <Distribution
                title="Распределение цен, ₽"
                bins={metrics.price_distribution}
              />
              <Distribution
                title="Распределение площадей, м²"
                bins={metrics.area_distribution}
              />
              <Distribution
                title="Распределение по комнатности"
                bins={metrics.rooms_distribution}
              />
            </div>
          ) : (
            <p className="notice">
              В этой версии нет подходящих записей для расчёта.
            </p>
          )}
        </>
      )}
    </DataView>
  );
}
