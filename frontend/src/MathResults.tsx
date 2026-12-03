import { useState } from "react";
import { DataTable, Metrics, Panel } from "./data-ui";
import { MathChart } from "./MathCharts";
import { Field, val } from "./MathDesigner";
import type { Report, Row, Stats } from "./math-api";

export function Summary({ stats }: { stats: Stats }) {
  return (
    <>
      <Metrics
        items={[
          { label: "Допустимо", value: stats.valid },
          { label: "Пропуски", value: stats.missing },
          { label: "Минимум", value: val(stats.minimum) },
          { label: "Максимум", value: val(stats.maximum) },
          { label: "Среднее", value: val(stats.mean) },
          { label: "Медиана", value: val(stats.median) },
          { label: "Покрытие весов", value: val(stats.coverage * 100) + "%" },
        ]}
      />
      {Object.keys(stats.quality).length > 0 && (
        <p>
          Диагностика ·{" "}
          {Object.entries(stats.quality)
            .map(([key, value]) => key + " " + value)
            .join(" · ")}
        </p>
      )}
    </>
  );
}

export function FactorDetails({
  row,
  adjustment = false,
}: {
  row: Row;
  adjustment?: boolean;
}) {
  const labels = adjustment
    ? ["Коэффициент", "До", "Значение", "После", "Изменение", "Применён"]
    : [
        "Фактор",
        "Исходное",
        "Нормализованное",
        "Исходный вес",
        "Нормализованный вес",
        "Эффективный вес",
        "Вклад",
      ];
  const contribution = adjustment ? 4 : 6;
  return (
    <>
      <DataTable title="Вклад факторов" columns={labels}>
        {row.contributions.map((factor) => (
          <tr key={String(factor[0])}>
            {factor.map((item, i) => (
              <td key={i}>{val(item)}</td>
            ))}
          </tr>
        ))}
      </DataTable>
      {row.baseline_contributions?.length ? (
        <details className="expand">
          <summary>Вклады базового сценария</summary>
          <DataTable title="Базовые вклады" columns={labels}>
            {row.baseline_contributions.map((factor) => (
              <tr key={String(factor[0])}>
                {factor.map((item, i) => (
                  <td key={i}>{val(item)}</td>
                ))}
              </tr>
            ))}
          </DataTable>
        </details>
      ) : null}
      <MathChart
        title="Диаграмма вклада факторов"
        options={{
          xAxis: {
            type: "category",
            data: row.contributions.map((item) => item[0]),
          },
          yAxis: { type: "value" },
          series: [
            {
              type: "bar",
              data: row.contributions.map((item) => item[contribution]),
            },
          ],
        }}
      />
    </>
  );
}

export function Comparison({ report }: { report: Report }) {
  if (!report.comparison || !report.alternative) return null;
  const { matched, changed, mean_delta, examples } = report.comparison;
  return (
    <Panel title="Сравнение сценариев">
      <Metrics
        items={[
          { label: "Среднее базовое", value: val(report.mean) },
          {
            label: "Среднее альтернативное",
            value: val(report.alternative.mean),
          },
          { label: "Сопоставимых чисел", value: matched },
          { label: "Изменившихся строк", value: changed },
          { label: "Средняя разница", value: val(mean_delta) },
        ]}
      />
      {matched > 0 && (
        <MathChart
          title="График сравнения сценариев"
          options={{
            legend: { top: 0 },
            xAxis: {
              type: "category",
              data: examples.map((item) => String(item.source_row)),
            },
            yAxis: { type: "value" },
            series: [
              {
                name: "Базовый",
                type: "bar",
                data: examples.map((item) => item.baseline),
              },
              {
                name: "Альтернативный",
                type: "bar",
                data: examples.map((item) => item.value),
              },
            ],
          }}
        />
      )}
      <DataTable
        title="Таблица сравнения"
        columns={[
          "Строка",
          "Базовый",
          "Альтернативный",
          "Разница",
          "Разница, %",
        ]}
      >
        {examples.map((row) => (
          <tr key={row.source_row}>
            <td>{row.source_row}</td>
            <td>{val(row.baseline)}</td>
            <td>{val(row.value)}</td>
            <td>{val(row.absolute)}</td>
            <td>{val(row.relative_pct)}</td>
          </tr>
        ))}
      </DataTable>
    </Panel>
  );
}

export function SensitivityResults({ report }: { report: Report }) {
  const effects = report.sensitivity ?? [];
  const [profile, setProfile] = useState("");
  const active =
    effects.find((effect) => effect.field + "/" + effect.key === profile) ??
    effects[0];
  if (!active) return null;
  return (
    <>
      <Panel title="Чувствительность результата">
        <MathChart
          title="Tornado · диапазоны дельт"
          options={{
            legend: { top: 0 },
            grid: { left: 150, right: 40, top: 42, bottom: 40 },
            xAxis: { type: "value" },
            yAxis: {
              type: "category",
              inverse: true,
              data: effects.map((effect) => effect.field + "/" + effect.key),
            },
            series: [
              {
                name: "Нижняя граница",
                type: "bar",
                data: effects.map((effect) => effect.minimum_delta),
              },
              {
                name: "Верхняя граница",
                type: "bar",
                data: effects.map((effect) => effect.maximum_delta),
              },
            ],
          }}
        />
        <DataTable
          title="Ранг чувствительности"
          columns={["Ранг", "Параметр", "Минимум Δ", "Максимум Δ", "Макс. |Δ|"]}
        >
          {effects.map((effect, i) => (
            <tr key={effect.field + effect.key}>
              <td>{i + 1}</td>
              <td>
                {effect.field} / {effect.key}
              </td>
              <td>{val(effect.minimum_delta)}</td>
              <td>{val(effect.maximum_delta)}</td>
              <td>{val(effect.effect)}</td>
            </tr>
          ))}
        </DataTable>
      </Panel>
      <Panel title="Профиль изменения параметров">
        <Field name="Параметр на графике">
          <select
            value={active.field + "/" + active.key}
            onChange={(event) => setProfile(event.currentTarget.value)}
          >
            {effects.map((effect) => (
              <option
                key={effect.field + "/" + effect.key}
                value={effect.field + "/" + effect.key}
              >
                {effect.key}
              </option>
            ))}
          </select>
        </Field>
        <MathChart
          title="Линейная диаграмма чувствительности"
          options={{
            xAxis: {
              type: "value",
              scale: true,
              name: active.key,
              nameLocation: "middle",
              nameGap: 29,
            },
            yAxis: { type: "value" },
            series: [
              {
                name: active.key,
                type: "line",
                data: active.points.map((point) => [
                  point.input,
                  point.absolute,
                ]),
              },
            ],
          }}
        />
        {effects.map((effect) => (
          <details className="expand" key={effect.field + effect.key}>
            <summary>{effect.key}</summary>
            <DataTable
              title={"Точки " + effect.key}
              columns={[
                "Вход",
                "Результат",
                "Разница",
                "Разница, %",
                "Сопоставлено",
              ]}
            >
              {effect.points.map((point) => (
                <tr key={point.input}>
                  <td>{val(point.input)}</td>
                  <td>{val(point.value)}</td>
                  <td>{val(point.absolute)}</td>
                  <td>{val(point.relative_pct)}</td>
                  <td>{point.matched}</td>
                </tr>
              ))}
            </DataTable>
          </details>
        ))}
      </Panel>
    </>
  );
}
