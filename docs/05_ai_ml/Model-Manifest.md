# Model Manifest — PHASE 05.1

Метаданные источников повторно проверены 1 декабря 2026 года перед загрузкой. Публичные издатели, тег и ревизия, лицензии, длины и опубликованные SHA‑256 совпали с согласованной партией. Фактическая длина и SHA‑256 загруженных файлов совпали с манифестом.

| Артефакт | Источник / точная версия | Лицензия | Фактический размер, Б | SHA‑256 |
|---|---|---|---:|---|
| `llama-b12774-bin-win-cpu-x64.zip` | GGML `ggml-org/llama.cpp`, `b12774`, pre-release, CPU x64. Исполняемый build `12774`, commit `171527522`. | MIT | 25 288 075 | `44b70b20f3374eec3d16a002beceefef33cc3565678caeb3eea5f6cacba61836` |
| `Qwen3-1.7B-Q4_K_M.gguf` | Unsloth `unsloth/Qwen3-1.7B-GGUF`, `d7f544eead698dbd1f15126ef60b45a1e1933222`. Исходная модель Qwen. | Apache 2.0 | 1 107 409 472 | `b139949c5bd74937ad8ed8c8cf3d9ffb1e99c866c823204dc42c0d91fa181897` |
| **Итого** | Одна утверждённая партия | | **1 132 697 547** | |

Источники доставки указаны для конкретного закреплённого артефакта. [GitHub API releases b12774](https://api.github.com/repos/ggml-org/llama.cpp/releases/tags/b12774), [архив GGML](https://github.com/ggml-org/llama.cpp/releases/download/b12774/llama-b12774-bin-win-cpu-x64.zip), [метаданные GGUF](https://huggingface.co/api/models/unsloth/Qwen3-1.7B-GGUF/revision/d7f544eead698dbd1f15126ef60b45a1e1933222?blobs=true), [GGUF Unsloth](https://huggingface.co/unsloth/Qwen3-1.7B-GGUF/blob/d7f544eead698dbd1f15126ef60b45a1e1933222/Qwen3-1.7B-Q4_K_M.gguf), [карточка исходной модели Qwen](https://huggingface.co/Qwen/Qwen3-1.7B).

## Дополнительная модель PHASE 05.1B

| Артефакт | Издатель / ревизия | Лицензия | Размер, Б | SHA‑256 |
|---|---|---|---:|---|
| `Qwen3-4B-Instruct-2507-Q4_K_M.gguf` | Unsloth `unsloth/Qwen3-4B-Instruct-2507-GGUF`, `a06e946bb6b655725eafa393f4a9745d460374c9`. `base_model` указывает `Qwen/Qwen3-4B-Instruct-2507`. | Apache 2.0 | 2 497 281 120 | `3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597` |

Издатель, ревизия, формат и квантование проверены до загрузки. Размер и SHA‑256 получены из опубликованного LFS pointer и совпали с фактическим файлом. Установленный `b12774` новее документированной минимальной поддержки Qwen3, идентификатор архитектуры оригинала — `qwen3`. Instruct‑2507 использует только non-thinking. [Ревизия Unsloth](https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF/tree/a06e946bb6b655725eafa393f4a9745d460374c9), [LFS pointer](https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF/raw/a06e946bb6b655725eafa393f4a9745d460374c9/Qwen3-4B-Instruct-2507-Q4_K_M.gguf), [исходная модель](https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507), [поддержка llama.cpp](https://github.com/QwenLM/Qwen3/blob/main/docs/source/run_locally/llama.cpp.md).

Локальный файл установлен в `data/ai-models/`. Провайдер перед запуском сверяет оба закреплённых артефакта по отдельности и запускает только выбранную модель. Для 4B при контексте 2 048 оценка перед запуском составляет 2 497 281 120 Б веса, 288 МиБ KV и до 1 536 МиБ рабочих буферов по консервативной оценке. Расчётный бюджет 4 409 883 744 Б плюс 2 ГиБ запаса системы. Жёсткий предел дерева 5 ГиБ. [Конфигурация модели](https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507/blob/main/config.json).
