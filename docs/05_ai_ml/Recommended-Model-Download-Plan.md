# Recommended Model Download Plan — на согласование

Порядок ниже рассчитан для одного CPU-процесса на Windows x64. Метаданные издателей проверены 1 декабря 2026 года. Загрузка моделей, установка runtime и глобальные изменения в PHASE 05.0 не выполнялись.

## Партия 1 — ровно один CPU runtime и один GGUF

| Файл | Версия, объём и SHA‑256 |
|---|---|
| `llama-b12774-bin-win-cpu-x64.zip` | Переносимый CPU-архив GGML, `b12774`, 25 288 075 Б. SHA‑256 `44b70b20f3374eec3d16a002beceefef33cc3565678caeb3eea5f6cacba61836`. [Релиз издателя](https://github.com/ggml-org/llama.cpp/releases/tag/b12774) |
| `Qwen3-1.7B-Q4_K_M.gguf` | `unsloth/Qwen3-1.7B-GGUF`, ревизия `d7f544eead698dbd1f15126ef60b45a1e1933222`, 1 107 409 472 Б. SHA‑256 `b139949c5bd74937ad8ed8c8cf3d9ffb1e99c866c823204dc42c0d91fa181897`. [Артефакт Unsloth](https://huggingface.co/unsloth/Qwen3-1.7B-GGUF/blob/d7f544eead698dbd1f15126ef60b45a1e1933222/Qwen3-1.7B-Q4_K_M.gguf) |

Всего **1 132 697 547 Б** загрузки. Перед загрузкой проверить наличие хотя бы 7 ГиБ под архив, распаковку и резерв 5 ГиБ. Перед инференсом иметь не менее 5 ГиБ доступной RAM. Плановый предел рабочего процесса — 3 ГиБ при сохранении 2 ГиБ для системы. Распаковать в отдельный `data/ai-runtime/llama-b12774`, веса положить в `data/ai-models/`. Оба каталога локальные и игнорируются. Проверить SHA‑256 до запуска. Запустить CPU-only с одним слотом, 4 потоками, контекстом 2 048 и 512 выходными токенами. Использовать локальный путь к весам и loopback, не использовать авторазрешение моделей по сетевому ID. Первое испытание — 3 записи `dev`.

## Партия 2 — отдельное согласование после LLM

Модель `intfloat/multilingual-e5-small` ревизии `614241f622f53c4eeff9890bdc4f31cfecc418b3`. Нужны `onnx/model.onnx` 470 268 510 Б, `tokenizer.json` 17 082 730 Б, `config.json` 655 Б, `onnx/config.json` 653 Б, `special_tokens_map.json` 167 Б, `tokenizer_config.json` 443 Б. Общий объём перечисленных модельных файлов **487 353 158 Б**. SHA‑256 основного ONNX `ca456c06b3a9505ddfd9131408916dd79290368331e7d76bb621f1cba6bc8665`, токенизатора `0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39`. [Ревизия автора](https://huggingface.co/intfloat/multilingual-e5-small/tree/614241f622f53c4eeff9890bdc4f31cfecc418b3).

Для отдельного Python 3.12 venv кандидаты `onnxruntime==1.32.0` CPU x64, Windows wheel 16 698 767 Б, и `tokenizers==0.23.3`, wheel 2 872 101 Б. У ONNX Runtime нужны `flatbuffers`, `numpy`, `packaging`, `protobuf`, у tokenizer — `huggingface-hub` и его зависимости. До согласования второй партии разрешить и зафиксировать дерево версий и размеры всех колёс. Нагрузка для первой партии E5 — FP32, запуск с CPUExecutionProvider, 4 потока и 4 коротких входа по одному. Плановый бюджет worker 1,5 ГиБ, системный резерв 2 ГиБ. [ONNX Runtime PyPI](https://pypi.org/project/onnxruntime/1.32.0/), [tokenizers PyPI](https://pypi.org/project/tokenizers/0.23.3/).

Дальше использовать по одному дополнительному артефакту по результатам ошибок. `1.7B Q5_K_M` имеет смысл для проверки потерь квантизации. `4B Instruct Q4_K_M` проверяет пользу увеличения модели. `8B` остаётся резервом для машины с достаточным запасом RAM. `E5-base` и затем `Qwen3-Embedding-0.6B` сравниваются по росту recall и MRR. [Размеры и ревизии LLM](LLM-Candidate-Matrix.md), [эмбеддинги](Embedding-Candidate-Matrix.md).
