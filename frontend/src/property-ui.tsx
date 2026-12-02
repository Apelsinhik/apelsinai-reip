import { fieldLabels, propertyLabels, type PropertyType } from "./research";

export function PropertyFilter({
  value,
  onChange,
  label = "Тип недвижимости",
  initial = "Все типы",
  allowUnknown = true,
}: {
  value: PropertyType | "";
  onChange: (value: PropertyType | "") => void;
  label?: string;
  initial?: string;
  allowUnknown?: boolean;
}) {
  return (
    <label className="field">
      <span>{label}</span>
      <select
        value={value}
        onChange={(event) =>
          onChange(event.currentTarget.value as PropertyType | "")
        }
      >
        <option value="">{initial}</option>
        {(Object.entries(propertyLabels) as [PropertyType, string][])
          .filter(([key]) => allowUnknown || key !== "unknown")
          .map(([key, text]) => (
            <option key={key} value={key}>
              {text}
            </option>
          ))}
      </select>
    </label>
  );
}

export const fieldLabel = (key: string) =>
  fieldLabels[key as keyof typeof fieldLabels] ?? key;

const values: Record<string, string> = {
  connected: "Подключено",
  available: "Доступно для подключения",
  boundary: "По границе участка",
  planned: "Планируется",
  absent: "Отсутствует",
  unknown: "Не определено",
  brick: "Кирпич",
  wood: "Дерево",
  aerated_concrete: "Газобетон",
  frame: "Каркас",
  block: "Блок",
  paved: "Асфальт",
  gravel: "Гравий или щебень",
  dirt: "Грунтовая",
  format_checked: "Формат проверен",
  review_required: "Нужна ручная проверка",
  externally_verified: "Внешняя сверка",
  object_matched: "Объект сопоставлен",
  structured: "Поле CSV",
  profile: "Профиль импорта",
  rule: "Предметное правило",
  manual: "Ручное уточнение",
  ai_candidate: "Кандидат AI",
  candidate: "Кандидат связи",
  rejected: "Отклонено",
};
export const valueLabel = (value: string) => values[value] ?? value;
