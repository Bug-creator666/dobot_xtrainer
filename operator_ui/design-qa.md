# Design QA — Xtrainer 工作台

> 2026-12-08 清理记录：历史中间截图、相机诊断图和临时预览文件已移入系统回收站。`qa/` 仅保留四个模块的 `live-*.png` 截图；下文其余图片路径为历史验证记录，不再对应现存文件。测试脚本、结果记录和素材来源说明保留。

final result: passed

当前显示方式（2026-12-08 用户最终确认）：已恢复原版固定框和 `object-fit: cover` 等比例裁切填满，放大按钮使用原生桌面窗口显示完整画面。采集和推理两页浏览器样式检查、前端构建通过；只改网页显示，未重启设备任务、未新增截图。下文 contain 与自适应高度方案均为历史记录。

## 2026-12-08：无任务栏图标的纯画面悬浮窗（当前版本）

- 按用户截图反馈，撤换每视角一个应用的实现。三路共用一个隐藏 Tk 显示程序，各视角使用不受窗口管理器管理的原生纯画面悬浮层，桌面只显示图像，不新增 Dock/任务栏应用图标。
- 拖动画面移动、右下角等比例缩放；悬停出现视角名、× 与缩放手柄，可用 ×、Esc 或右键菜单单独关闭。重复点击聚焦已有画面，关闭一路不影响其他路，全部手动关闭后隐藏显示程序退出；既有预览与设备生命周期保持分离。
- `qa/native-overlay-smoke.py` 实际 GUI 测试通过：同进程三窗口、图像已渲染、frame/window ID 不属于 _NET_CLIENT_LIST、拖动、缩放、单独关闭重开及清理。29 项后端测试通过，前端构建通过。
- `qa/native-camera-check.mjs` 正式页面检查通过：三路共享同一 PID，三个不同无边框窗口，跨模块复用，无浏览器弹窗、无页面错误、设备任务未变化。实际部署后确认显示进程在窗口管理器列表中的窗口数为 0；已查看纯画面截图和左侧 Dock 截图，没有之前三个额外齿轮应用项。
- 原来一视角一进程的两份源文件已移入回收站。已重启后端并恢复此前相机预览，采集保持停止，用户数据保持 1 条/220 帧；三路画面保留在桌面。临时截图与部署检查文件已清理。

## 2026-12-08：每视角原生应用窗口（历史版本，已撤换）

- 用户明确要求非浏览器窗口。右上角按钮已改为调用 `/api/cameras/window`，使用采集 Python 环境中的 Tkinter/Pillow 启动原生窗口。浏览器弹窗源码与旧专用 QA 脚本已移入回收站，主界面原版裁切预览不变。
- 三路窗口实际在 DISPLAY=:1 创建并显示，拥有独立进程与 X 窗口 ID；检查进程命令为 native_camera.py、GUI 为 Tkinter。720×540 完整图像渲染正常、支持系统拖动缩放；已查看右腕原生窗口客户区截图。
- 通过本机 HTTP 消费既有相机 JPEG，不另开 SDK、不修改数据或模型输入。原生窗口与网页、设备任务及后端寿命分离，使用本用户 Unix socket 复用/聚焦已有窗口，只由用户手动关闭；断流清除旧图并重连。
- 实际后端重启验证：三个原生窗口 PID 与窗口保留，服务离线时显示未就绪；重启并恢复原有预览后画面恢复。数据目录重启前后均为 1 条、220 帧；数据采集未重启。
- 29 项后端测试通过，含原生窗口参数校验、复用、无 DISPLAY 报错及启动不阻塞设备操作互斥锁。前端构建通过。
- `qa/native-camera-check.mjs` 正式页面验证通过：三路 API 返回实际 Tk 窗口、不同进程，同一视角和跨模块复用，浏览器弹窗数为 0、主界面仍可交互，无页面错误、设备任务未变化。三路原生窗口已保留在桌面，临时构建和截图已清理。

## 2026-12-08：三路浏览器弹窗（历史版本，已撤换）

- 三路右上角按钮分别通过浏览器原生弹窗打开 `/camera-view?view=top|left|right`，可同时在桌面通过系统标题栏拖动、缩放、单独关闭。重复点击同一视角聚焦已有窗口，跨模块复用；取消旧的单视角遮罩弹窗。
- 小窗沿用蓝白标题与状态风格，图像完整等比例显示；主界面原版框和 cover 裁切保持不变。独立状态轮询与画面刷新，不启动或停止设备，主界面关闭后仍可继续预览；断流、图像加载失败显示真实空状态并自动重试。
- `qa/camera-windows-check.mjs` 只读浏览器回归通过：三窗口同时显示、跨模块复用、主界面正常交互、960×720/420×420/360×300 缩放、单独关闭重开、弹窗拦截提示、断流与失败帧恢复、无效视角、主页面关闭后持续刷新。断流场景仅拦截测试浏览器请求，未改变实际相机状态。
- 三路实际 640×480 图像解码且 contain 验证通过；已打开并查看三张小窗截图。无页面错误、无后端修改请求，设备任务 ID 未变化；前端构建通过，临时截图已清理。

## 2026-12-08：恢复原版框，仅调整图像缩放（历史版本）

- 按用户最新反馈，恢复原版固定高度与响应式布局、名称和状态栏原位置。仅图像采用 `object-fit: contain`，比例不同允许留边，完整显示且不拉伸；不再按图像调整框高。
- 浏览器验证采集、推理两页的预览区高度恢复为：1920 宽时 430px、1440 时 378px、1100 时 372px、800 时 400px、390 时 355px。三路完整图像、放大功能及无横向溢出检查通过，无页面错误，前端构建通过；已查看 1440 宽局部截图。
- 未重启后端，设备任务 ID 未变化。临时截图检查后清理。

## 2026-12-08：按原始比例填满预览框

- 根据最新反馈，预览框高度随原始 4:3 图像自适应，取消各断点的固定高度；图像宽度填满卡片，按自然比例计算高度，消除画面区留边，同时完整显示且不拉伸。名称和状态栏继续在图像外。
- 同一组三路实时帧在同一 1440 × 1080 视口对照并查看；采集、推理在 1920、1440、1100、800、390 五种宽度通过浏览器验证：图像与原始宽高比一致、宽度填满卡片、图像上下紧贴名称和状态栏、无横向溢出。放大功能正常、无页面错误，前端构建通过。
- 未重启采集和相机，任务 ID 保持不变。临时对照截图已在检查后清理。

## 2026-12-08：相机预览完整视野

- 修复预览卡片的 `object-fit: cover` 裁切，顶部和左右腕相机统一使用 `contain` 等比例完整显示。名称与状态栏占独立行，不覆盖图像；采集和推理共用修改。
- 使用同一组三路 640 × 480 实时帧固定浏览器请求，对照修改前后同一 1440 × 1080 视口；已打开并检查两张局部截图，完整视野可见。比例不一致时保留留边。
- 浏览器验证采集、推理两页在 1920、1440、1100、800、390 五种宽度均完整显示三路画面、标签不遮挡、无横向溢出；放大按钮正常、无页面运行错误。前端构建通过。
- 本次只更新前端，采集和相机任务 ID 保持不变，没有重启后端或停止采集。临时对照截图检查后清理，不在项目新增中间图片。

## Comparison target and scope

- Source visual truth: `/home/dobot/robot_ws/dobot_xtrainer/PixPin_2026-12-07_22-04-58.png` (925 × 520 pixels).
- Scope: 用户要求借用浅色蓝白工业监控风格，为当前机器人项目设计四模块可交互原型；不是复制原能源业务、品牌或表格内容。
- Implementation URL: `http://127.0.0.1:4173/`.
- Desktop viewport: 1440 × 1080 CSS pixels, deviceScaleFactor 1. Full-page capture: `qa/collection-final.png`, 1440 × 1783 pixels. Four modules in `qa/four-modules.jpg`.
- Additional desktop captures: `qa/conversion-desktop.png`, `qa/training-desktop.png`, `qa/inference-desktop.png`.
- Responsive captures: `qa/inference-1100.png`, `qa/inference-800.png`, `qa/inference-390.png` (CSS widths 1100, 800, 390; viewport height 1000; density 1).
- Browser: installed Google Chrome through Playwright. Built-in browser access host was unavailable; user explicitly authorized Playwright for local checks.
- State: light theme; default collection state plus completed simulated collection record; ACT/π0.5 and local/remote states exercised; screenshots capture idle/stopped states. No robot or remote service calls.
- Normalization: source uniformly scaled to 1440 × 810; implementation cropped to the same 1440 × 810 top region, with no stretching of UI. Full implementation is separately inspected because camera workspace and forms intentionally require vertical scrolling.

## Evidence and comparisons

- Full-view combined comparison: `qa/comparison-final.jpg`, source and rendered implementation in one image at equal width. Source starts at left, implementation at right. This is a style/content adaptation, so business content and page heights intentionally differ.
- Focused combined comparison: `qa/comparison-focused.jpg`, source workflow/KPI region versus implementation workflow/KPI region. Checks blue/white palette, cyan industrial raster imagery, spacing, active blue pill, and four-column metrics.
- Initial evidence: `qa/comparison-initial.jpg`.
- Full four-module board and individual source-resolution captures were opened and inspected, including desktop forms and the 390 px camera layout.

## Comparison history and resolved findings

1. [P2, image quality/layout] Initial workflow banner cropped the top of the camera gantry, and small subtitle competed with the illustration. Evidence: `qa/comparison-initial.jpg`. Fix: increase desktop banner from 182 to 240 px (270 px on larger screens), use responsive banner sizes and hide the secondary overlay line. Post-fix: `qa/comparison-focused.jpg`, `qa/collection-final.png`; gantry and bases remain visible.
2. [P2, accessibility/interaction] Icon names polluted accessible button labels; collapsing navigation text at narrow widths removed readable module names. Fix: mark decorative library icons aria-hidden and assign module aria-label/title. Post-fix: all navigation tests pass at 1100, 800 and 390 px in `qa/browser-results.json`.
3. [P2, responsive image/layout] At 390 px, the original side-by-side large camera and narrow side cameras cropped the work surface and wrapped camera titles. Fix: stack top camera over two equal wrist cameras at mobile width; keep compact camera labels on one line. Post-fix: `qa/inference-390.png`; three scenes and all expand controls remain visible.
4. [P2, browser resource] Initial browser run reported a missing favicon resource. Fix: declare an empty favicon URI. Post-fix: full regression reports no console errors or failed resource responses.
5. [P2, modal keyboard behavior] Added Escape close, focus containment, focus restoration and document scroll lock to modal dialogs. Escape closure is covered in browser checks.

No actionable P0/P1/P2 findings remain within the requested prototype scope.

## Required fidelity surfaces

- Fonts/typography: Noto Sans CJK SC / Microsoft YaHei with sans-serif fallback; clear section and value hierarchy; 23 px headings, 27 px metrics, compact 11–13 px forms and tables. Chinese labels and numeric values inspected at source resolution. Source is itself compact; labels adapted to robot tasks.
- Spacing/layout rhythm: white fixed sidebar, slim white header, pale blue workspace, workflow banner, four metric cards, two-column task workspace, table and logs. Shared 15–18 px panel gaps, light borders and 5–7 px radii. Desktop workspaces intentionally prioritize camera/parameter area rather than the source energy charts. Narrow widths stack workspace columns without page overflow.
- Colors/tokens: primary `#0877f9`, page `#f4f7fb`, white surfaces, border `#e6edf5`, green `#18b591`; cyan image lighting matches source. Disabled, selected, running, success and idle states use consistent colors and labels. No full WCAG contrast certification is claimed.
- Image quality: generated 2172 × 724 raster workflow illustration follows source blue/white isometric industrial art direction. Reference scene photographs are real project dataset images. Aspect ratios are preserved, with responsive cover/contain where appropriate. No handcrafted SVG or CSS illustration substitutes. Ant Design Icons supplies UI icons.
- Copy/content: four project modules use Chinese task-specific labels; static images explicitly say non-live; device/resource/progress states are labelled simulation. Current prototype never sends motion commands or loads model weights. Dataset figures are example values, not a live scan.

## Functional verification

`qa/browser-results.json`: **27 checks passed, errors: []**.

- Image loading; simulated connect/start/pause/resume/save.
- Episode search empty state, details dialog and Escape close; camera enlargement.
- Multi-task add/edit/delete; conversion completion and transition to training.
- Default local training, ACT/π0.5 selection, advanced settings.
- Remote connection gate, simulated connection, training start/pause/resume/completion and transition to inference.
- Inference start disabled until check, initial-pose preview, confirmation, pause/resume/stop.
- Log collapse/expand and clear.
- All four modules checked for page-level horizontal overflow at 1100, 800 and 390 px.
- Production build and all 4 bundled packaging/static-worker checks pass. No physical-device, Python backend, real SSH, training, model, camera-stream or control-latency validation is implied.

## Follow-up polish

- P3: adjust the density and font scale after the user reviews the prototype on their main monitor.
- P3: add actual real-time plots and meaningful failure/reconnect states when Python backend integration is requested.

## Implementation checklist

- [x] Four interactive modules implemented in self-contained `operator_ui` directory.
- [x] Raster illustration and real reference frames placed in project assets.
- [x] Local preview running; build validated.
- [x] Browser interactions, screenshots, console and responsive layout checked.
- [x] Full-view and focused source/implementation comparisons inspected; P2 findings resolved.


## 2026-12-07 — Collection preparation update

- User-approved target: keep the existing collection screen, replace “连接设备” with “串口识别”, insert “主手调试” (3_just_buttonA.py) and “主手标定” (2_get_offset.py) before “开始采集”.
- Grounding source: `qa/collection-before-preparation.png`, previous working prototype at 1440 × 1080 CSS viewport and density 1. Implementation: `qa/collection-final.png`, same viewport/density; full page now 1440 × 1758 due to added serial/status/actions rows.
- Same-input full comparison: `qa/preparation-comparison-full.jpg`; focused comparison: `qa/preparation-comparison-focused.jpg`. Both opened and visually inspected. The extra panel height is intentional; existing typography, blue/white tokens, imagery and shared panel styling are preserved.
- Four actions are in reading order, laid out in two rows to fit the existing right panel. Four serial devices replace the former inaccurate “two arms + cameras” connection summary.
- Debug state evidence: `qa/hand-debug-desktop.png`; calibration evidence: `qa/calibration-desktop.png`, `qa/calibration-390.png`; narrow collection layout: `qa/collection-preparation-390.png`.
- Reviewed dialog fonts, spacing, colors, library icons, task copy and action visibility. No new raster imagery required. Calibration units and example values are explicitly labelled; saving only changes frontend state.
- Added checks: action order and identification gate, independent left/right A-key simulation, calibration pose confirmation/read/save. Existing recording checks now also verify preparation actions are disabled while recording. Both new dialogs exercised at 390 px, including Escape and page overflow checks. Full suite: 24 passed, console errors empty.
- Calibration remains optional for daily use with an existing configuration; no new mandatory recalibration gate. Serial identification does not claim cameras or robot controllers are connected.
- No actionable P0/P1/P2 findings in this iteration. Backend/script execution remains outside current prototype scope.
- final result: passed


## 2026-12-07 — Delete incorrect episode

- User-approved target: add a delete icon after each saved trajectory so an incorrect recording can be removed.
- Source: `qa/collection-before-delete.png` (1440 × 1758); implementation: `qa/collection-final.png` (1440 × 1783). Same desktop CSS viewport 1440 × 1080, density 1, light theme. Full-page screenshots differ in simulated records because the deletion journey was exercised; that content difference is intentional.
- Full-view source/implementation comparison: `qa/delete-comparison-full.jpg`. Focused table/action comparison: `qa/delete-comparison-focused.jpg`. Both combined comparisons opened and inspected.
- Confirmation evidence: `qa/delete-confirm-desktop.png`, `qa/delete-confirm-390.png`. The dialog identifies episode ID, task and frame count and supports Cancel, Escape, backdrop and explicit confirmation.
- Five fidelity surfaces: existing fonts and label hierarchy retained; row height increased 5 px to accommodate a 28 px icon target; established pale blue panels and red destructive-action treatment used; standard Ant Design delete icon with accessible row-specific label; copy clearly distinguishes removing a simulated record from deleting original files. No new raster assets required.
- Browser checks: cancellation and Escape retain the record; confirmed deletion removes a newly recorded demo and restores counts; deleting an example row reduces trajectory/frame counts; search and exported JSON exclude deleted rows. Mobile confirmation fits 390 px. Full suite 27 passed, errors empty; production build passes.
- No actionable P0/P1/P2 findings. Backend file deletion is not implemented or invoked. No original data was deleted.
- final result: passed

## 2026-12-07 — Remove workflow heading

- Exact user visual target: `/home/dobot/robot_ws/dobot_xtrainer/截图 2026-12-07 23-08-11.png` (246 × 45), showing “从示教到智能执行”. Remove that heading only; preserve artwork and navigation.
- Before and after rendered banner captures: `qa/workflow-before-heading-removal.png`, `qa/workflow-after-heading-removal.png`. Same 1440 × 1080 CSS viewport, density 1; same collection idle state. Whole-banner region comparison is sufficient because no other UI regions changed.
- Same-input visual comparison: `qa/workflow-heading-removal-comparison.jpg`, opened and inspected. No scaling or density normalization needed. Heading removed without changing banner geometry, artwork sharpness/crop, palette, layout rhythm, icon styling or remaining typography/copy.
- Browser check: all four workflow navigation buttons function; removed text absent in all modules; page errors empty. Production build passes.
- No P0/P1/P2 findings. Final result: passed.

## 2026-12-07 — Xtrainer artwork reference update

- User selected illustration-only use, focusing on the first “数据采集” and fourth “模型推理” scenes. Hardware visual truth: `/home/dobot/robot_ws/dobot_xtrainer/PixPin_2026-12-07_23-11-25.png`. Style truth: original `public/assets/workflow.png` and existing blue/white workflow banner.
- New generated raster: `public/assets/workflow-xtrainer-v2.png` (2172 × 724), edited using built-in ImageGen with both the old banner and exact hardware reference. Prompt/provenance recorded in `qa/xtrainer-art-prompt.txt`. Original retained.
- Before/after browser banner evidence: `qa/workflow-before-xtrainer.png` and `qa/workflow-xtrainer-1440.png`; same idle collection state, viewport 1440 × 1080 CSS pixels, density 1, same banner crop. Full-view combined comparison: `qa/xtrainer-style-comparison.jpg`, opened and inspected.
- Focused same-input hardware comparison: `qa/xtrainer-hardware-comparison.jpg`, user reference alongside first and fourth rendered machine detail crops. This comparison is normalized for inspection, not a CAD dimension validation. Full rectangular gantry, suspended small camera, long blue outer arm links, inward white links, pointed grippers and compact black inner leaders are present in both scenes.
- Fonts/copy: editable module text remains unchanged, no image-generated text. Spacing/layout: unchanged four-column workflow and banner geometry. Colors/tokens: existing white/blue palette and cyan platforms retained. Image quality: clear coherent raster rendering; data/compute server scenes retained in the center with minor generative rendering variation. Icons: existing library icons unchanged.
- Browser captures inspected at desktop widths 1440 and 1920. Additional rendered capture checks: 1100, 800 and 390. All four module buttons load the new asset; no horizontal page overflow or console errors. Evidence: `qa/workflow-xtrainer-*.png`, `qa/xtrainer-art-results.json`. Production build passes.
- This is a visual illustration adaptation, not an interactive or engineering 3D model. No actionable P0/P1/P2 findings within the selected scope.
- final result: passed

## 2026-12-07 — Remove read-only rehearsal module

- User-approved change: remove “只读预演” from model inference. Removed the form checkbox, execution-mode metric card, state variable and corresponding confirmation/log mode text. Kept initial-pose preview and preflight checks. Backend robot scripts are unchanged; prototype still simulates all execution.
- Before source: `qa/inference-before-remove-dry-run.png`; after: `qa/inference-no-dry-run-1440.png`. Same fresh idle ACT inference state, 1440 × 1080 CSS viewport, density 1. Full view and focused source/implementation comparisons combined and inspected: `qa/inference-no-dry-run-comparison.jpg`, `qa/inference-no-dry-run-focused.jpg`.
- Fonts, colors, artwork and icons unchanged. Layout intentionally uses three equally sized desktop metric columns after removal; configuration panel is shorter by one checkbox row. Standalone task copy and confirmation no longer offer the removed mode. The mobile third metric spans the row without page overflow.
- Browser validation: removed text absent, exactly three metrics; initial-pose preview still works, start gated by preflight, confirmation no longer shows execution mode, start/stop simulation works. Widths 1440, 1100, 800 and 390 checked; no page overflow or console errors. Evidence: `qa/inference-no-dry-run-*.png`, `qa/remove-dry-run-results.json`. Production build passes.
- No actionable P0/P1/P2 findings.
- final result: passed

## 2026-12-07 — Supplied DOBOT brand logo

- Exact user source: `/home/dobot/robot_ws/dobot_xtrainer/截图 2026-12-07 23-23-25.png`, 246 × 45 pixels. Copied unchanged to `public/assets/dobot-logo.png`; no generated/handcrafted replacement.
- Replaced top-left XTRAINER icon/text lockup with the supplied DOBOT 越疆机器人 image. Desktop uses native-height cropping of surrounding white space via object-fit/object-position; no image stretching. Narrow sidebar shows the supplied graphic mark at the same height. Accessible name and brand-link home navigation retained.
- Source/implementation in one comparison input: `qa/dobot-logo-source-comparison.png`, supplied full image versus desktop and narrow-sidebar captures. Before/after brand comparison: `qa/dobot-logo-before-after.png`. Full rendered context: `qa/dobot-logo-workspace.png`. Opened and inspected source comparison and full context; brand colors/lettering are accurate and uncropped in full desktop treatment, with intentional icon-only crop for narrow navigation.
- Captures at CSS widths 1440, 1100, 800 and 390, viewport height 1080, density 1: `qa/dobot-logo-*.png`. Logo source dimensions verified, page overflow absent, click from inference returns to collection. Results: `qa/dobot-logo-results.json`. Production build passes.
- Fonts: brand lettering retained inside original asset; all other type unchanged. Spacing/layout: existing 79 px brand region and sidebar widths retained. Colors: original supplied blue/white retained. Image quality: original 246 × 45 raster displayed without upscaling. Copy/content: new alt and link labels identify 越疆机器人. No actionable P0/P1/P2 findings.
- final result: passed


## 2026-12-08 — Real backend integration

- User-authorized scope: connect real functionality using the approved visual design; later instructions reserve π0.5 inference and change deletion to direct system recycle without confirmation.
- Source visual truth: approved brand/art/layout in `qa/dobot-logo-workspace.png` and the preceding inference reference. Implementation source: `qa/live-collection.png`, `qa/live-conversion.png`, `qa/live-training.png`, `qa/live-inference.png`; production URL http://127.0.0.1:4173/.
- Full-view same-input source/implementation comparison: `qa/connected-design-comparison.jpg` at 1440px equal width and density 1, source collection idle versus real collection idle. Focused controls/camera comparison: `qa/connected-design-focused.jpg`. Both were opened and inspected. Source static camera frames are intentionally replaced by the real disconnected-camera empty state; that semantic change is expected, not missing artwork.
- Primary desktop viewport: 1440 × 1080 CSS px, density 1. Full-page collection capture size: 1440 × 1976 pixels. Additional widths 1100, 800, 390 checked on all four modules. `qa/live-inference-390.png` is the latest narrow view.
- Fidelity: supplied logo and generated Xtrainer illustration unchanged; Noto/sans-serif type hierarchy, blue/white palette, borders and panel rhythm retained. Four-module navigation, form density, camera layout, real state labels and logs match the approved design language. New environment/SSH/FPS/path fields are required to make displayed choices actionable. Existing generic simulated resources/curves have been removed.
- [P2, resolved] Mobile camera empty-state content overlapped the wrist-camera footer. Fix: reduced the side-camera icon and spacing and hid the duplicate inner title at mobile width. Recaptured the same 390px inference view and inspected; the status line is now visible inside each camera panel.
- Browser functionality: real dataset details/frame loads; system recycle deletion without a dialog; real conversion script completes and opens training; local/remote fields; π0.5 inference disabled; ACT preflight gate. No hardware start buttons were clicked during QA. Results in `qa/connected-browser-results.json` and `qa/live-service-results.json`.
- Main verification evidence and limits: `qa/functional-integration.md`. Actual file conversion, ACT one-step GPU training, recycle restore, and process tests pass. SDK/device and remote-host end-to-end checks are not claimed.
- No actionable P0/P1/P2 design findings remain. Minor follow-up: adjust density/font scale if the user requests it after using real devices.
- final result: passed


## 2026-12-08：转换源轨迹进度卡片

仅更新“源轨迹”卡片内容为实际已完成/总数，保留既有布局和风格；读取观测、三路视频编码、元信息整理、失败/取消分别显示状态。`qa/conversion-progress-check.mjs` 使用隔离 API 样本验证 1/60、2/60、60/60 及不同源目录不串进度，1440/390 宽度无溢出，未新增截图。真实转换与数据语义验证见 functional-integration.md。


## 2026-12-08：训练时间展示

训练监控时间项更新为“耗时 / 预计总时长”，使用时:分:秒；窄窗口允许两部分自然换行，数字使用等宽排版。`qa/training-time-check.mjs` 验证初始化、运行、暂停、继续、收尾、完成、失败/取消，以及四种视口宽度无横向溢出和邻列遮挡；未新增截图。
