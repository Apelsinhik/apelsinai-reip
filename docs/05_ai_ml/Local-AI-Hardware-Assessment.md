# Local AI Hardware Assessment — PHASE 05.0

Профиль для локальных испытаний REIP на Windows x64.

| Компонент | Факт |
|---|---|
| CPU | 4 ядра и 8 логических процессоров. Базовый профиль использует CPU-бинарник x64 с AVX2. [Метод проверки](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-isprocessorfeaturepresent) |
| GPU | GPU-профиль требует отдельного испытания. Выделенную VRAM и общую системную память проверяют раздельно. [DXGI](https://learn.microsoft.com/en-us/windows/win32/api/dxgi/ns-dxgi-dxgi_adapter_desc1) |
| RAM | Около 16 ГиБ в контрольном профиле. Доступный объём проверяется перед испытанием по порогам прогона. |
| Хранилище | Резерв рассчитывается из размеров весов, runtime и рабочих результатов. |

Первый профиль использует CPU. Перед испытанием Vulkan offload проверяют VRAM и совместимость сборки. Файлы Qwen 4B и 8B уже превышают сценарный бюджет в 2 ГиБ. [Матрица LLM](LLM-Candidate-Matrix.md), [результаты CPU](Inference-Benchmark-Report.md).
