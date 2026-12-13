# План реализации: взгляд разработчика

Основа: исследования 01–03, дампы kAPI7/kAPI5/ksConstants и справка SDK v25. Имена ниже проверены по TLB, если не помечены «проверить».

## 1. Стек и архитектура

**Выбор: Python 3.13 + FastMCP (пакет `mcp`) + pywin32 с ранним связыванием, работа вне процесса КОМПАС.** Ядро делаем заменяемым.

| Вариант | Плюсы | Минусы |
|---|---|---|
| Python + pywin32 (выбран) | всё установлено; быстрые итерации; `execute_python` на том же языке; так сделаны freecad-, blender-MCP и большинство Kompas-MCP | COM без типов: закрываем фасадом и стабами из TLB; кэш gen_py бывает сломан |
| C#/.NET (Sklyarov) | строгий interop | второй рантайм; escape-hatch на C# неудобен модели |
| In-process (cad-lab) | главный поток КОМПАС, проще с Undo и диалогами | сборка и регистрация RTW/.NET 4.8, падение плагина роняет КОМПАС |

Исполнитель спрятан за интерфейсом `Executor`. Если spike (фаза 0) покажет, что Undo-контейнеры или диалоги вне процесса не работают, добавим `InProcExecutor`: тонкую .NET-библиотеку с JSON-RPC на 127.0.0.1 и токеном. Фасад и инструменты при этом не меняются.

Раннее связывание: `gencache.EnsureModule` по GUID kAPI7/kAPI5, собственный каталог `gen_py`; пересобирается при смене `IApplication.BuildNumber`.

```
 MCP-клиент (Claude Code / Desktop)
        │ stdio, JSON-RPC (MCP 2026-07-28, stateless)
 ┌──────▼─────────────────────────────────────────┐
 │ transport: FastMCP, tools/list в стабильном    │
 │ порядке, outputSchema, annotations, tasks-ext  │
 ├────────────────────────────────────────────────┤
 │ tools/: тонкие обёртки, pydantic-схемы,        │
 │ toolboxes, handles ↔ JSON, ImageContent        │
 ├────────────────────────────────────────────────┤
 │ facade/ «kompas facade»: Doc, Part, Sketch,    │
 │ Assembly, Drawing, Spec, Export, Inspect,      │
 │ Stage (транзакции), Verify. Типизирован, только │
 │ мм/градусы, без COM-объектов наружу            │
 ├────────────────────────────────────────────────┤
 │ executor/: ComExecutor                         │
 │  STA-поток (CoInitializeEx APARTMENTTHREADED)  │
 │  очередь заданий → Future, таймаут на задание  │
 │  watchdog-поток (Win32/UIA, без COM)           │
 │  mutex Local\KompasMcpComLock, HideMessage     │
 │  PumpWaitingMessages между заданиями           │
 ├────────────────────────────────────────────────┤
 │ adapters/: Com7Adapter (+API5 bridge) | Mock   │
 └──────┬─────────────────────────────────────────┘
        │ COM out-of-proc
   KOMPAS.Application.7 (attach через ROT → CreateObject)
```

Подключение: сначала `GetActiveObject("KOMPAS.Application.7")`, и только потом `Dispatch`. API5 — через `KOMPAS.Application.5`. Касты (`IKompasDocument1`, `IKompasDocument3D1`, `IModelContainer`, `IMassInertiaParam7`) — через `QueryInterface`/`CastTo`.

## 2. Handles и ссылки

Протокол stateless, поэтому каждый вызов получает явные handles. Handle — непрозрачная строка, которая сама себя описывает:

- `doc:<uuid8>`: в реестре сервера хранятся `PathName` и `Reference`. Если реестр потерян (перезапуск сервера), handle восстанавливается по пути из `IDocuments` (формат `doc:path:<base64url>` как запасной).
- `obj:<doc>:<id>`, где `id` = `IKompasDocument1.GetObjectId(obj, parent)` (есть с v21). Обратное разрешение: `FindObjectById`. Это устойчивая ссылка на объект дерева: эскиз, операцию, компонент, вид. В фазе 0 проверить, что id переживает `RebuildDocument` и сохранение/открытие.
- `topo:<doc>:r<rev>:<kind>:<n>`: грани и рёбра, полученные из `IFeature7.ModelObjects`, `PickModelObjects`, `CollectFacesChain`. Действуют только в ревизии `rev`.
- Ревизия — счётчик сервера. Растёт при мутации через фасад и при обнаружении внешней правки (`Changed`, `IFeature7.UpdateStamp` верхней детали). Устаревший `topo:` отклоняется с `STALE_REF`. Вместо него можно передать семантический селектор `{feature, normal:[0,0,1] | point:[x,y,z]}`: фасад разрешает его заново через `IFace.GetNormal/GetPoint` и `FindObjectsByPoint`.

Неявного «активного документа» нет. Единственное исключение — `doc_active()`, который возвращает handle.

## 3. Транзакции = записи Undo

Что нашлось в SDK:
- API7: свойства `IKompasDocument3D.UndoContainer` (BOOL, «включить/отключить объединение команд в Undo») и `EnableUndo`; `IKompasDocument3D1.ClearUndo()`; `IKompasDocument2D1.UndoContainer / EnableUndo / ClearUndo`; `IProcessParam.EnableUndoRedo`; `IProcess3D.ClearProcessUndo`.
- API5: `ksDocument2D.ksUndoContainer(add)` (true открывает контейнер, false закрывает) и `ksEnableUndo`.
- Отдельного метода `Undo()` в API нет. Откат выполняется командой: `IDocumentFrame.ExecuteKompasCommand(ksCMEditUndo=57643, False)`, Redo — `ksCMEditRedo=57644`. Перед вызовом проверяется `IsKompasCommandEnable`.

Реализация `Stage`:
1. `stage_begin(doc, label)`: снимок метрик (число операций, `LastFeature`, масса/объём), затем `UndoContainer=True`. Одновременно открыта одна стадия на документ.
2. Мутации выполняются только через фасад; каждая сразу проверяется.
3. `stage_commit`: `UndoContainer=False`, после этого контрольная проверка.
4. `stage_abort`, или ошибка внутри стадии: `UndoContainer=False`, затем ksCMEditUndo один раз. После этого сверяем снимок (число операций, `LastFeature`). При расхождении включается запасной откат: удаляем созданные в стадии объекты (`IKompasDocument1.Delete` или `IFeature7.Delete` по журналу id в обратном порядке). Если и он не помог, возвращаем `ROLLBACK_INCOMPLETE` и инструкцию для человека.
5. Если во время стадии пользователь правил документ вручную, стадия принудительно закрывается, как у cad-lab.
6. Пробный прогон `dry_run=true`: begin → действие → verify → abort, в ответе — измеренные метрики. Для сборок с внешними ссылками есть `sandbox_copy`: работа с копией во временном файле.

Риск: то, что один контейнер даёт ровно один шаг Ctrl+Z во внешнем COM-клиенте, и то, как контейнер ведёт себя с `ISketch.BeginEdit/EndEdit`, надо проверить в фазе 0. Если это не подтвердится, остаётся только запасной откат по журналу.

## 4. Каталог инструментов MVP (28)

Обозначения: R — readOnly, D — destructive, I — idempotent; у всех `openWorld=false`. Мутации принимают общие параметры `stage?`, `dry_run?`, `screenshot?` и возвращают `receipt`.

**core/session (всегда активны)**
1. `kompas_status()` R: версия (`GetSystemVersion`, `BuildNumber`), лицензия (`IApplicationLicenseManager`), состояние исполнителя, наличие модального окна.
2. `kompas_connect(mode="attach"|"start", visible=true)` I.
3. `doc_list()` R; 4. `doc_open(path, read_only?)`; 5. `doc_create(kind: part|assembly|drawing|spec|fragment, template?)`; 6. `doc_save(doc, path?)` D (перезапись разрешена только внутри allowed roots); 7. `doc_close(doc, save=false)` D.
8. `stage_begin/commit/abort(doc, …)`: три инструмента, `abort` помечен D.
9. `toolbox_open(name)` / `toolbox_list()`: включает группы и шлёт `notifications/tools/list_changed`.

**part3d**: 10. `part_extrude(doc, sketch, depth, direction, op: boss|cut, through?)` (`IExtrusion`, `ICutExtrusion`); 11. `part_revolve(doc, sketch, axis, angle)` (`IRotated`); 12. `part_fillet_chamfer(doc, edges, kind, size)` (`IFillet`/`IChamfer`); 13. `part_hole(doc, face, point, d, depth, thread?)` (`IHole3D`); 14. `part_pattern(doc, features, kind: linear|circular|mirror, …)`; 15. `part_set_variable(doc, name, value)` I и `part_set_material(doc, name, density?)` I.
**sketch**: 16. `sketch_create(doc, plane|face, entities[])`. Это пакетный эскиз: линии, дуги, окружности, прямоугольники, ограничения в одном вызове (`ISketch.BeginEdit` → `IDrawingContainer` → `EndEdit`). Режим редактирования эскиза никогда не остаётся открытым между вызовами.
**assembly**: 17. `asm_add_component(doc, path, placement)` (`IParts7.AddFromFile`); 18. `asm_mate(doc, kind, a, b, params)` (`IMateConstraints3D.Add`); 19. `asm_check_collisions(doc)` R (`ICollisions`, v25).
**drawing**: 20. `drw_create_views(doc, model, views[], scale)` (`IViews.AddStandartViews`, `IAssociationView`); 21. `drw_add_dimension(doc, view, kind, refs)` (`ISymbols2DContainer`); 22. `drw_set_stamp(doc, cells{id:text})` I (`IStamp.Text`, проверка `IsCellPresent`).
**spec**: 23. `spec_build_from_assembly(asm, spec_doc?)`, 24. `spec_export(doc, path, fmt: xlsx|ods)` (`ISpecificationDescription.Export`).
**export**: 25. `export_model(doc, path, fmt: step|iges|stl|x_t|sat)` (`ConvertToAdditionFormat` + `IAdditionConvertParameters`); 26. `export_drawing(doc, path, fmt: pdf|dxf|svg|png)` (`IConverter`/`SaveAsToRasterFormat`, DXF через API5 `ksSaveToDXF`).
**inspect** (все R): 27. `inspect_model(doc, detail)`: дерево (`IFeature7.SubFeatures`, `Valid`, `ObjectError`), переменные, МЦХ (`IMassInertiaParam7`), габарит (`IPart7.GetGabarit`); `inspect_faces(doc, feature)`; `view_capture(doc, orientation?, size?)` → ImageContent.
**code**: 28. `execute_python(code, doc?, timeout?)` D, выключен по умолчанию (см. §5).

**Ресурсы** (дублируются read-only инструментами): `kompas://status`, `kompas://docs`, `kompas://doc/{h}/tree`, `kompas://doc/{h}/variables`, `kompas://doc/{h}/mass`, `kompas://doc/{h}/stamp`, `kompas://doc/{h}/preview.png`, `kompas://api/{Interface}` (выжимка из TLB и справки SDK; заменяет api_doc), `kompas://log/tail`.
**Prompts**: `design_part_from_sketch`, `make_drawing_for_part` (виды, размеры, штамп), `assembly_with_bom`, `review_model` (только инспекция).
**SERVER_INSTRUCTIONS**: мм/градусы; эскиз одним вызовом; topo-ссылки живут одну ревизию; после таймаута не повторять вслепую.

## 5. execute_python

- Включается флагом `KOMPAS_MCP_ALLOW_CODE=1` или профилем `power`. По умолчанию инструмента нет даже в `tools/list`.
- Код выполняется на STA-потоке исполнителя, всегда внутри автоматической стадии (ошибка вызывает abort) и с таймаутом.
- В пространство имён попадают `kf` (фасад), `doc` и `raw` (сырые COM-объекты, доступ только через `kf.raw(handle)`, с отметкой в аудите). Результат — то, что код положил в `result` (JSON-сериализуемое), плюс stdout и traceback.
- AST-проверка запрещает `import` вне allowlist (`math`, `json`) и вызовы `open`, `exec`, `__import__`. Это защита от ошибок модели, а не песочница, и описание инструмента так и говорит.
- Аудит: `%LOCALAPPDATA%\kompas-mcp\audit.jsonl` (код и его sha256, doc, длительность, исход, ревизии).

## 6. Верификация и визуальная обратная связь

После каждой мутации фасад выполняет `verify()`:
- `RebuildDocument()`, затем по новой операции `IFeature7.Valid`, `State`, `ObjectError` и `IApplication.KompasError.Code/Description`;
- дельта метрик (`IMassInertiaParam7.Volume/Mass/Area` с `LengthUnits` в мм, `IPart7.GetGabarit`, число тел `ResultBodies`) против ожиданий: вырез должен уменьшить объём, бобышка — увеличить;
- `receipt = {op, created:[obj:…], rev_before, rev_after, metrics_before/after, warnings, verification:"measured"|"partial"}`.

Скриншот делается двумя способами, выбор автоматический:
1. **Основной** — `IKompasDocument1.SaveAsToRasterFormat(FileName, IRasterConvertParameters)` с `ReturnResultAsArrayBytes=True`: PNG сразу в `ResultArrayBytes`, без временного файла и без зависимости от окна. В фазе 0 проверить, работает ли это для 3D и при скрытом КОМПАС. Ориентацию задаём через `IViewProjectionManager`.
2. **Запасной** — `PrintWindow(hwnd, PW_RENDERFULLCONTENT)` по `IDocumentFrame.GetHWND()` (D3View): вид «как у пользователя». Со свёрнутым окном не работает, тогда возвращаем `WINDOW_MINIMIZED`.
По умолчанию мутации возвращают только текст. `screenshot=true` добавляет ImageContent (≤1024 px).

## 7. Ошибки, диалоги, разрыв связи

- Единый формат: `isError=true`, `structuredContent={code, message, kompas_error:{code,desc}, hint, retryable}`. Коды: `STALE_REF`, `NOT_FOUND`, `VALIDATION`, `KOMPAS_ERROR`, `TIMEOUT_UNKNOWN_OUTCOME`, `MODAL_DIALOG`, `CONNECTION_LOST`, `BUSY`, `ROLLBACK_INCOMPLETE`, `LICENSE`.
- **Таймаут**: зависший COM-вызов прервать нельзя. Future завершается с `TIMEOUT_UNKNOWN_OUTCOME` и `operation_id`, исполнитель переходит в состояние `poisoned` (новые задания получают `BUSY`), пока поток не вернётся. Инструмент `kompas_status` показывает, что именно ожидается. Автоповтора нет: модель должна вызвать `inspect_model` и сверить ревизию.
- **Длинные операции** (> 20 с) идут через расширение Tasks с `operation_id`.
- **Диалоги**: на время задания `HideMessage=ksHideMessageNo (2)` (подавляет не все диалоги), после — обязательно 0. Watchdog-поток каждые 500 мс ищет через Win32 и UI Automation (без COM) top-level окна процесса КОМПАС с владельцем `MainWindowHandle`, когда главное окно disabled. Через UIA читаются заголовок и текст, в том числе у WPF-окон v25, где BM_CLICK не работает. По умолчанию watchdog **не кликает**, а возвращает `MODAL_DIALOG` с текстом. Опция `KOMPAS_MCP_DIALOG_POLICY=dismiss` разрешает закрывать «Нет/Отмена» через `InvokePattern`, но только диалоги из allowlist. Для зависших процессов — `IApplication.StopCurrentProcess`.
- **Разрыв связи**: HRESULT `RPC_E_DISCONNECTED (-2147417848)`, `RPC_S_SERVER_UNAVAILABLE (-2147023174)`, `-2147023170`, `CO_E_OBJNOTCONNECTED (-2147220995)` переводятся в `CONNECTION_LOST`. Реестр handles сбрасывается, `doc:` восстанавливается по путям при `kompas_connect`. Переподключение — только явным вызовом.
- Mutex `Local\KompasMcpComLock` (именованный, через `win32event`): второй экземпляр сервера переходит в read-only или получает `BUSY`.

## 8. Тестирование

1. **Unit** на `MockAdapter`: in-memory модель документа, дерева и метрик. Покрывает фасад, handles, стадии и ошибки, работает в CI без Windows-COM. Ответы mock помечены `"backend":"mock"`.
2. **Контрактные по TLB**: `tools/gen_stubs.py` через `pythoncom.LoadTypeLib` генерирует `.pyi` и `api_manifest.json`. Тест проверяет, что каждое имя, которое использует фасад (декоратор `@uses("IPart7.GetGabarit")`), есть в TLB установленной версии. Рассинхрон версий ловится без КОМПАС.
3. **Интеграционные** (`KOMPAS_INTEGRATION=1`, маркер `kompas`, временные каталоги): каждый инструмент, стадия и откат, диалог-ловушка, таймаут.
4. **Golden-модели**: 6–8 сценариев (пластина с отверстиями, вал с резьбой, массив, сборка из 3 деталей, чертёж со штампом, спецификация, STEP). Эталоны — JSON-метрики (объём ±0.1 %, габарит ±0.01 мм, число граней и операций) и PNG (только информативно).
5. **Протокольные**: pytest-клиент `mcp` по stdio проверяет стабильность `tools/list`, схем и аннотаций.

## 9. Репозиторий и фазы

```
kompas-mcp/
  pyproject.toml
  src/kompas_mcp/
    server.py
    tools/{core,part3d,sketch,assembly,drawing,spec,export,inspect,code}.py
    facade/{doc,part,sketch,assembly,drawing,spec,export,inspect,stage,verify,handles}.py
    executor/{com_executor,watchdog,dialogs,mutex,errors}.py
    adapters/{com7,api5_bridge,mock}.py
    resources.py prompts.py config.py audit.py
  tools/{gen_stubs.py,tlb_dump.py,sdk_index.py}
  stubs/ (kAPI7.pyi, kAPI5.pyi, api_manifest.json)
  tests/{unit,contract,integration,golden/{models,expected}}
  docs/{plan,research,STABILITY.md}
```

| Фаза | Содержание | Оценка (чел.-дни) |
|---|---|---|
| 0. Spike | attach, gen_py, UndoContainer + ksCMEditUndo, GetObjectId после rebuild, SaveAsToRasterFormat в байты, поведение HideMessage/WPF-диалогов | 4–5 |
| 1. Каркас | executor, mutex, watchdog, ошибки, handles, mock, stub-генератор, core/session, inspect, ресурсы | 7–8 |
| 2. 3D-деталь | sketch, part3d, verify, stage, view_capture, golden 1–3 | 8–10 |
| 3. Сборка, чертёж, спецификация | assembly, drawing, spec, golden 4–6 | 10–12 |
| 4. Экспорт и code | export, execute_python, аудит, Tasks для длинных операций | 5–6 |
| 5. Укрепление | интеграционный прогон, STABILITY.md, профили read-only/power, упаковка (.mcpb, uvx) | 5–6 |
| **Итого** | | **39–47** |

## 10. Открытые вопросы и риски

- **Undo вне процесса**: даёт ли `UndoContainer` одну запись и как он ведёт себя с режимом эскиза. Если нет — откат по журналу, затем, возможно, `InProcExecutor`.
- **`GetObjectId`**: устойчив ли после rebuild, сохранения и `RollBackFeature`, работает ли для компонентов сборки.
- **WPF-диалоги v25**: полнота UIA-дерева, ложные срабатывания watchdog.
- **SaveAsToRasterFormat** для 3D и в скрытом режиме.
- **Лицензии**: Home/Учебная — только некоммерческое использование; Invisible лицензируется отдельно; тестируем на легальной лицензии.
- **gen_py** при смене версии КОМПАС: пересборка по BuildNumber и контрактные тесты.
- Пользователь кликает в КОМПАС во время задания. Есть проверка UpdateStamp; нужна ли ещё блокировка через `EnableTaskAccess`?
- Таймауты по умолчанию (30 с, для сборок 120 с) подобрать по замерам.
- От конструктора нужен перечень обязательных в MVP сопряжений, размеров и элементов ГОСТ-оформления.
