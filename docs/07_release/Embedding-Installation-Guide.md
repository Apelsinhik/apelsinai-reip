# Локальная установка multilingual-e5-small

Профиль использует FP32 ONNX из репозитория intfloat на ревизии `614241f622f53c4eeff9890bdc4f31cfecc418b3`, под лицензией MIT. В поставку входят граф, самодостаточный `tokenizer.json` и три файла конфигурации. Общий размер — **487 352 505 байт**. Список файлов закреплён в [манифесте](../05_ai_ml/Model-Manifest.md). [Карточка модели](https://huggingface.co/intfloat/multilingual-e5-small), [закреплённая ревизия](https://huggingface.co/intfloat/multilingual-e5-small/tree/614241f622f53c4eeff9890bdc4f31cfecc418b3).

Из корня Windows-рабочей копии с Python 3.12:

~~~powershell
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r .\backend\requirements-embeddings.lock
.\.venv\Scripts\python.exe -m scripts.install_e5
.\.venv\Scripts\python.exe -m scripts.install_e5 --verify-only
~~~

По умолчанию установка записывает файлы в игнорируемый `data/embedding-models/multilingual-e5-small`. Для уже установленной копии можно указать `REIP_E5_ARTIFACT_ROOT` в локальном `.env`. Проверьте путь командами `git check-ignore` и `--verify-only`. При наличии файлов их размеры и хэши проверяются до использования.

Запускается CPU-провайдер ONNX Runtime. Приложение проверяет наличие артефактов при обычной работе. Граф и токенизатор загружаются при построении индекса или текстовом поиске и освобождаются после операции. [ONNX Runtime Python](https://onnxruntime.ai/docs/get-started/with-python.html), [архитектура поиска](../03_architecture/Semantic-Search-Architecture.md).
