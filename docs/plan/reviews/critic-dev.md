# Ревью черновиков плана: взгляд разработчика

Проверено по дампам kAPI7/kAPI5/ksConstants, справке SDK v25 и установленному пакету `mcp` 2.0.0. КОМПАС не запускался.

## 1. Блокирующие замечания

**B1. Зависший COM-вызов навсегда «отравляет» сервер.** В dev §7 исполнитель остаётся в состоянии `poisoned`, «пока поток не вернётся». Если поток не вернётся, сервер мёртв до перезапуска клиента. Что предлагаю:
- (а) на STA-потоке зарегистрировать `IMessageFilter` (`pythoncom.CoRegisterMessageFilter`). `RetryRejectedCall` даёт ограниченный повтор при `SERVERCALL_RETRYLATER`. `MessagePending` по дедлайну возвращает `PENDINGMSG_CANCELCALL`, либо вызов отменяется через `CoEnableCallCancellation`/`CoCancelCall` (ctypes, ole32). Клиентский поток освобождается с `RPC_E_CALL_CANCELED`, КОМПАС при этом продолжает работу, исход остаётся неизвестным;
- (б) запасной вариант: вынести `ComExecutor` в дочерний процесс-воркер (JSON по pipe). Тогда при жёстком таймауте воркер убивается и запускается заново с повторным attach и сменой поколения handles. Убиваем свой воркер, КОМПАС не трогаем;
- (в) `execute_python` с `while True:` блокирует STA без всякого COM. Нужно прерывание через `PyThreadState_SetAsyncExc` или выполнение в том же воркере, который можно убить.

В фазу 0 добавить тест «искусственно повешенный вызов → сервер жив».

**B2. Откат через `ksCMEditUndo` может отменить действие пользователя.** Если стадия ничего не записала в Undo (пустой контейнер, ошибка до первой мутации, `EnableUndo=False` в скрытом режиме), то единственный Ctrl+Z откатит чужую правку. Что предлагаю: выполнять Undo только тогда, когда снимок до/после показывает изменения, а после Undo сверять снимок с исходным. Журнал запасного отката должен хранить **обратные операции**, а не только id созданных объектов: `Delete` не вернёт старое значение переменной из `part_set_variable` или прежний материал.

**B3. Открытая стадия между вызовами смешивает правки агента и пользователя.** `stage_begin`…`stage_commit` разнесены по ходам модели, и всё это время `UndoContainer=True` склеивает в одну запись и ручные действия пользователя в совместной сессии. Что предлагаю: в MVP стадия живёт внутри одного вызова (автостадия на каждую мутацию плюс инструмент `batch(doc, ops[])` для атомарной последовательности). Явные `stage_*` оставить на v1, с TTL и handle `stage:<doc>:<n>`.

**B4. Объём MVP расходится между черновиками.** Конструктор относит к MVP S1–S5, а чертёж (S7), спецификацию (S8), сборку (S9) и коллизии (S6) — к v1. У разработчика они в MVP (фаза 3, 10–12 дней, `asm_check_collisions`). Что предлагаю: MVP = S1–S5 плюс `drw_set_stamp` и экспорт, а фазу 3 перенести в v1. Это компенсирует неучтённые работы из S1.

**B5. Пакет `mcp` 2.0.0 устроен не так, как пишет план.** Класса `FastMCP` в нём нет, сервер — `mcp.server.mcpserver.MCPServer`. Поддерживаются и handshake-версии (последняя 2025-11-25), и 2026-07-28. Расширение Tasks в SDK не реализовано, есть только каркас расширений (`server/extension.py`). Что предлагаю: исправить имена. Длинные операции делать через собственные инструменты `job_start`/`job_status(op_id)`, а Tasks подключать, если клиент их объявил. Тестировать обе ветки протокола, потому что Claude Desktop/Code может согласовать legacy-версию.

## 2. Существенные

1. **Toolboxes и `list_changed` противоречат stateless-модели.** В 2026-07-28 клиенты кешируют `tools/list` (SEP-2549), а набор инструментов, зависящий от сессии, ломает воспроизводимость. Предлагаю статичный набор, который выбирается профилем (`KOMPAS_MCP_PROFILE`/`toolsets`) при старте.
2. **Счёт инструментов занижен.** Заявлено 28, фактически около 35 (stage×3, toolbox×2, set_variable и set_material, inspect×3). Общие параметры `stage?/dry_run?/screenshot?` у каждой мутации раздувают схемы. Предлагаю цель ≤25 активных; `dry_run` оставить только у `batch`; убрать `toolbox_*`; объединить `inspect_*`.
3. **Пробелы относительно user stories и golden-набора.** Нет оболочки (G4 → `part_shell`). `part_revolve` не умеет вырез (проточка в G2 → `op: boss|cut`). Нет переименования операций (п. 2 у конструктора → параметр `name` у каждой мутации). Нет комментария и выражения переменной (`IVariable7.Note/Expression` есть). Связь размеров эскиза с переменными не описана в `sketch_create`. Материал задаётся свободным текстом, хотя конструктор требует выбор из справочника (нужен `material_find` и проверка). S4 пакетный → `export_batch(folder, formats)` как job. G3 (листовой металл) входит в golden MVP, хотя сам S11 отнесён к v2: убрать G3 из MVP.
4. **Защита пользовательских файлов решена тремя разными способами:** у конструктора elicitation, у сисадмина `overwrite=true` + `.bak`, у разработчика «внутри allowed roots». Elicitation в 2026-07-28 идёт через MRTR, и поддержка в клиентах не гарантирована. Предлагаю единый механизм: `overwrite=true` + `.bak` + `destructiveHint`, а elicitation использовать, только если клиент его поддерживает.
5. **`HideMessage` глобален для приложения.** В режиме attach он автоматически отвечает «Нет» и на диалоги пользователя, а если вызов завис, остаётся равным 2. Предлагаю включать его только вокруг конкретных операций (экспорт, закрытие) и сбрасывать в `finally` и в watchdog.
6. **UIA — это COM.** Утверждение «Win32/UIA без COM» неверно: потоку watchdog нужен `CoInitializeEx(MTA)` и `IUIAutomation2.ConnectionTimeout`, иначе он повиснет вместе с КОМПАС.
7. **STA-поток должен постоянно прокачивать сообщения.** Цикл нужно строить на `MsgWaitForMultipleObjects` + `PumpWaitingMessages`, а не на блокирующем `queue.get()`. Отдельно определить семантику `notifications/cancelled`: отменить можно только задание, которое ещё не начато.
8. **Противоречия в жизненном цикле.** Разрыв связи: у разработчика `CONNECTION_LOST`, повторное подключение только явное, `doc:` восстанавливается по пути; у сисадмина `KOMPAS_DISCONNECTED`, авто-reattach на следующем вызове, все handles недействительны. Mutex: `Local\KompasMcpComLock` на всё время жизни против `Local\KompasMcp-<SID>` с ожиданием на мутацию. Разработчик пишет «ROT → CreateObject», сисадмин запрещает тихий `Dispatch`. Предлагаю единый словарь ошибок в `errors.py` и одно решение по каждому из трёх пунктов: явный reattach, поколение соединения в handle, mutex по PID КОМПАС, без неявного запуска.
9. **Матрица v23–v25 и API только из v25.** Разработчик использует API, появившиеся только в v25 (`ICollisions`, `IsCellPresent`, `ISpecificationDescription.Export`), а GUID TypeLib одинаковы. Нужны capability-флаги, определяемые при подключении (`hasattr` по gen_py), и скрытие инструментов, которым не хватает API.
10. **Mock «с метриками» — это мини-CAD.** Считать объём в mock дорого и бесполезно. Предлагаю простой fake для handles, стадий и ошибок плюс record/replay COM-ответов, снятых в интеграционных прогонах.
11. **Оценка 39–47 дней не включает работу сисадмина:** doctor/diag, `.bak`, матрицу версий, подписи, self-hosted runner, а также изготовление 12 эталонных моделей конструктором. Для полного объёма реалистично 60–70 чел.-дней. Для MVP = S1–S5 с ops-минимумом — около 40–45 с буфером 20 %. Spike (4–5 дней) при шести неизвестных занижен: заложить 6–7 дней и критерии go/no-go для `InProcExecutor`.

## 3. Мелкие

- Ключ gen_py «по `BuildNumber`» требует живого COM, а это курица и яйцо. Брать FileVersion `KOMPAS.exe` (как у сисадмина).
- В §6 не указано, что `IRasterConvertParameters` получают через `GetInterface(ksObjectRasterConvertParameters=10130)`. `ResultArrayBytes` приходит как SAFEARRAY: проверить тип в pywin32.
- `ExecuteKompasCommand` через `IDocumentFrame`: у скрытого документа фрейма может не быть, нужна обработка.
- Отслеживать занятость пользователя через `IKompasDocument1.IsActiveProcessRunning` и `IKompasDocument3D1.EditObject`, а не только по `Changed`. `Changed` означает «изменён с момента сохранения» и не годится как счётчик.
- `ksUndoContainer`/`ksEnableUndo` в API5 есть только у `ksDocument2D`; для 3D — только API7.
- `uvx kompas-mcp@1.4.2` в примере выглядит как реальная версия: заменить на `<version>`.
- Явно выставлять `IMassInertiaParam7.MassUnits` (не только `LengthUnits`).

## 4. Проверка имён API

| Имя | Статус | Где |
|---|---|---|
| IKompasDocument3D.UndoContainer / EnableUndo (get/put) | ✔ | kAPI7; справка `ikompasdocument3d_undocontainer.html` |
| IKompasDocument3D1.ClearUndo, LastFeature, RollBackFeature, PickModelObjects, CollectFacesChain, ConvertToAdditionFormat, ViewProjectionManager | ✔ | kAPI7 |
| IKompasDocument2D1.UndoContainer / EnableUndo / ClearUndo | ✔ | kAPI7 |
| IProcessParam.EnableUndoRedo, IProcess3D.ClearProcessUndo | ✔ | kAPI7 |
| ksDocument2D.ksUndoContainer / ksEnableUndo | ✔ | kAPI5 |
| ksDocument3D.ksUndoContainer | ✘ нет | только у ksDocument2D |
| IKompasDocument1.GetObjectId(Object,Parent) / FindObjectById(Id,Parent) | ✔ (v21; Parent «не используется») | kAPI7, справка |
| IKompasDocument1.SaveAsToRasterFormat(FileName,Param), Delete, IsActiveProcessRunning | ✔ | kAPI7 |
| IRasterConvertParameters.ReturnResultAsArrayBytes / ResultArrayBytes | ✔ | kAPI7, справка |
| IDocumentFrame.GetHWND / ExecuteKompasCommand / IsKompasCommandEnable | ✔ | kAPI7 |
| IApplication.IsKompasCommandEnable, ExecuteKompasCommand, HideMessage, StopCurrentProcess, EnableTaskAccess, BuildNumber, GetSystemVersion, MainWindowHandle, PumpWaitingMessages | ✔ | kAPI7 |
| ksCMEditUndo=57643, ksCMEditRedo=57644 | ✔ | ksConstants, ksKompasCommandEnum |
| ksHideMessageNo=2 | ✔ | ksConstants, ksHideMessageEnum |
| IFeature7.Valid/State/ObjectError/ModelObjects/SubFeatures/ResultBodies/UpdateStamp/Delete/Name | ✔ | kAPI7 |
| IMassInertiaParam7.Volume/Mass/Area/LengthUnits/MassUnits/CalculationMethod | ✔ | kAPI7 |
| IPart7.GetGabarit/FindObjectsByPoint/SetMaterial/VariableTable; IVariable7.Note/Expression | ✔ | kAPI7 |
| IFace.GetNormal/GetPoint; IViews.AddStandartViews; IStamp.Text/IsCellPresent; ISpecificationDescription.Export; IDrawingDocument.RebuildViews/SetCurrentModel/LinkWithModel; IConverter.Convert; ksDocument2D.ksSaveToDXF | ✔ | kAPI7/kAPI5 |
| ICollisions, ICheckGeometry, IViewProjectionManager, IApplicationLicenseManager, IAdditionConvertParameters, IMirrorPattern | ✔ (интерфейсы) | kAPI7 |
| «mirror» как ICircularCopy/IMirrorCopy | ✘ | правильно IMirrorPattern/ICircularPattern |
| FastMCP в mcp 2.0.0 | ✘ | есть `MCPServer` (`mcp.server.mcpserver`) |
| Tasks (io.modelcontextprotocol/tasks) в SDK | ✘ | только каркас extension |

Ни одного вымышленного имени API КОМПАС в черновике разработчика не найдено. Непроверенной остаётся семантика: будет ли `UndoContainer` работать вне процесса, переживёт ли id перестроение, умеет ли растровый экспорт 3D. Это задачи фазы 0.

## 5. Что сохранить

- Слоистая архитектура `transport → tools → facade → executor → adapter` с заменяемым `Executor` (переход на InProc без переписывания инструментов).
- Самоописывающиеся handles с ревизией, `STALE_REF` и семантические селекторы граней.
- Receipt с измеренными метриками до/после и `verification: measured|partial`.
- Контрактные тесты `@uses("IPart7.GetGabarit")` против TLB: дешёвая защита от рассинхронизации версий.
- Честная формулировка «execute_python — не песочница», выключение по умолчанию, аудит с sha256. AST-проверку называть lint-ом, а не защитой: через `kf.raw` и `LibraryManager` код всё равно может загрузить что угодно.
- У сисадмина: изолированный и версионированный gen_py, `doctor`, attach без тихого запуска, только stdio. У конструктора: SERVER_INSTRUCTIONS и golden-набор с JSON-ожиданиями.
