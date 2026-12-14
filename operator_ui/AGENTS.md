# Prototype Instructions

Run the local server yourself and open the preview in the browser available to this environment. Do not give the user server-start instructions when you can run it.

Before making substantial visual changes, use the Product Design plugin's `get-context` skill when the visual source is unclear or no longer matches the current goal. When the user gives durable prototype-specific design feedback, preferences, or decisions, record them in `AGENTS.md`.

When implementing from a selected generated mock, treat that image as the source of truth for layout, component anatomy, density, spacing, color, typography, visible content, and hierarchy.

Build app UI in `src/`. Keep `.openai/hosting.json`, `worker/index.js`, `scripts/prepare-sites-build.mjs`, and `tests/sites-worker.test.mjs` intact so the same local prototype can be handed to Sites. Before a Sites handoff, run `npm run build` and `npm run test:sites`; the build must leave `dist/client/index.html`, `dist/server/index.js`, and `dist/.openai/hosting.json`.

## Current workspace decisions
- 路径下拉顶部有筛选框和右上角的“确定”按钮。单击选中一项，双击文件夹进入子目录，通过“上一级”返回，点击“确定”填入选中的路径。列表不放箭头或隐藏项开关。新输出目录在路径输入框中补写目录名。远程训练路径使用 SSH 浏览远程目录，测试连接可在路径选定前执行。自动关联的起始位姿只读，活动任务对应字段禁用。
- 新打开的页面中，路径、实验名称和任务提示词只显示占位提示。打开路径下拉从对应机器的根目录 / 浏览。活动任务恢复其配置。起始位姿默认由用户选择，仍可主动开启自动关联。
- 工作台设置包含两个独立的 Conda 环境下拉框、电脑密码、三路相机序列号和工作空间范围。数采和推理框选择 dobot_xtrainer 环境目录，训练框选择 lerobot 环境目录供本机训练使用。后台使用各目录下的 bin/python。密码留空保留。空间范围以毫米为单位，包含左右臂各自的 X 范围和 Z 下限、两臂共用的 Y 范围，保存到 dobot_settings.ini 的 WORKSPACE 段，下次启动采集生效。
- 中文双臂机器人工作台，保持当前浅蓝白色工业监控风格、四模块导航和布局；不重新设计已确认页面。
- 顶栏右侧显示连接状态、本地模式和通知，省略用户头像、姓名和账户设置。
- 当前是实际功能接入版本：本地 Python 后端管理真实子进程、目录和日志；设备、模型任务必须由用户显式启动，服务启动与页面打开不自动操作设备。
- 后端标准库实现；硬件与训练在配置的独立 Python 环境中执行。允许必要的 CLI 参数、遥测和退出适配，不随意改变 ACT 图像/状态预处理和动作语义。
- 采集准备顺序：串口识别（1_find_port.py）→ 主手调试（3_just_buttonA.py）→ 主手标定（2_get_offset.py）→ 开始采集。开始整场采集后，用实体 A 键控制跟随，B 键开始/结束每条轨迹。
- 采集配置的保存目录是父目录，数据集名称单独填写为一级文件夹。轨迹实际保存到「父目录/数据集名称/collect_data」，表单显示完整路径。采集任务提示词可留空，未填写的轨迹显示为“未标注任务”。
- 标定读取与保存分离，确认保存时备份并更新 ini；主手、相机与机器人资源应有互斥与退出清理。
- 用户最新删除方式：每条轨迹点击删除图标即通过 gio 移入系统回收站，不弹二次确认、不永久删除；采集过程中允许删除已保存轨迹，无需停止整场采集；当前录制及最后一帧写入期间禁止删除该轨迹，转换活动期间禁止删除。
- 支持本地/远程 ACT 与 π0.5 训练，默认本地；π0.5 推理仅预留接口，明确禁用实际启动。
- 远程训练的测试连接、路径下拉和训练支持 SSH 密码或密钥。密码留空使用密钥，填写的密码只用于认证，不写入任务记录或导出文件。SSH 主机指纹须已核对并信任。
- 远程训练区提供上传转换后的 LeRobot 数据集和下载完整权重目录。选择源目录和目标父目录，保存到目标父目录下的同名目录。传输显示进度、状态和保存路径，使用临时目录接收，完成后发布且不覆盖已有目标。
- 模型推理已移除“只读预演”选项和执行模式卡片，保留起始位姿预览、运行前检查、暂停/继续和停止。
- 保留用户的 DOBOT 越疆机器人 Logo（dobot-logo.png）。流程图第一、第四处用参考图 PixPin_2026-12-07_23-11-25.png 中的 Xtrainer 外观（workflow-xtrainer-v2.png），不显示“从示教到智能执行”标题。
- 相机关闭/未就绪时显示空状态。三路实时预览各自连接，超时自动重连；重连期间网页标明“画面暂停”，仅展示本次预览的最后一帧。相机断开时显示设备未找到，重新接入后自动恢复。采集帧在取流失败时立即失效。
- 采集启动自动连接三路相机，并在使能前确认每路收到新帧。网页预览可在采集期间单独开关，关闭时后台继续读取采集帧。没有预览时，采集结束释放相机；三路缺帧或超时仍阻止启动或停止采集。
- 网页的「启动预览」和「关闭预览」切换采集时的 `show_img`，三路画面只在网页内预览。直接运行 `data_collection/run_control.py` 时，`show_img` 默认开启，在桌面使用 OpenCV 三路拼接窗口。

- 相机预览恢复原版：固定高度、布局、名称和状态栏位置不变，框内图像使用 cover 等比例裁切填满、不留边；右上角放大窗口完整显示。采集与推理共用此显示方式，只影响网页预览，不修改采集数据或模型输入。

- 相机右上角按钮打开原生桌面纯画面悬浮窗，不使用浏览器弹窗，也不在系统任务栏/左侧 Dock 增加应用图标。三路共用一个隐藏的 Tk 显示进程，可同时显示；拖动画面移动、右下角等比例缩放、悬停右上角 × 或 Esc/右键菜单手动关闭。重复点击聚焦已有画面；关闭一路不影响其他路，全部关闭后显示进程退出。只读取现有 JPEG，不另开 SDK、不控制机器人；关闭网页、切换页面、停止预览或退出后端不自动关闭已打开的画面。

- 转换页面的“源轨迹”卡片实时显示已完成/总数（如 1/60），一条轨迹三路视频均编码并校验完成后才累计；读取与元信息整理单独显示阶段，失败/取消保留实际完成数，切换源目录不沿用旧任务计数。不改动转换数据格式和动作语义。

- 训练监控的任务耗时显示“已耗时 / 预计总时长”（时:分:秒），优先按实际日志 step_s 估算剩余步数，旧日志用连续进度测速；初始化显示估算中，暂停不猜测预计时长，完成后显示实际总时长，失败/取消不显示虚假 ETA。仅前端估算，不改变训练执行。

- 数据转换默认同时生成 doc/state_center.json（三路首帧视觉 medoid 对应的首帧 14 维原始状态）及 doc/replay.jsonl（全部轨迹按帧顺序的 episode_index/frame_index/state）。命令行和上位机均默认开启，两个文件写完后才显示转换完成。

- 推理默认自动关联数据集 doc/state_center.json：优先所选权重 train_config.json 的 dataset.root，再用最近成功转换目录/已保存的数据集位姿路径。可取消自动关联手动指定。转换完成仅更新路径，运行中不切换、不自动复位；运行前检查按状态 mean/std/count 验证与权重一致。保留 start_pose.py 作为读取/校验/复位实现，act_start_pose.json 保留为旧命令行默认备用。

- 模型推理页左侧“双臂关节状态”下方加入“重置机械臂”和“轨迹复现”卡片，宽屏并排、窄屏纵排，沿用现有浅蓝白风格。重置调用 scripts/reset_robot.py，固定全局速度 100%、界面移除速度输入框，经采集过渡点恢复初始化并夹爪归零；复现卡片仅保留单条原始轨迹目录、读取校验、复现一次和停止，默认实际记录状态与自动频率。两者不依赖相机/模型，与采集、推理、主手调试及标定共享机器人/串口互斥；页面打开不启动运动。活动任务刷新页面后恢复配置，运动前显式点按钮；停止/后端退出清理拥有的服务。

- 用户最新精简要求（截图 2026-12-08 17-36-50.png）：轨迹复现卡片仅保留原始轨迹目录和读取/开始/停止按钮及任务状态徽标；移除目录提示、数据源选择、频率输入、帧数时长摘要和进度提示。网页默认回放实际记录状态、自动读取频率；独立脚本的可选参数继续可用。
