# Xtrainer 双臂机器人工作台

Xtrainer 工作台提供数据采集、数据转换、模型训练和 ACT 真机推理。浏览器和 Python 后端通过本机 HTTP 接口通信。后端部署在连接机械臂、主手和相机的电脑上，训练也可以交给另一台 GPU 主机。

## 部署篇

### 1. 解压新的dobot_xtrainer项目

- **系统**：推荐 Ubuntu 24.04 LTS（x86_64）。随项目提供的两个 Conda 安装脚本只支持 Linux x86_64。
- **工作台**：Node.js 22+、npm 和 Python 3.10+。Node.js 用于安装和构建前端，工作台服务使用 Python 标准库。
- **任务环境**：安装 Miniconda 或 Miniforge。用 GPU 训练或推理时，另外安装与任务环境 CUDA 版本兼容的 NVIDIA 驱动。当前环境锁定版本见 `install_env/` 下的两个脚本。
- **桌面功能**：轨迹回收站需要 `gio`。独立相机窗口需要后端电脑有桌面会话，并且采集 Python 环境能导入 Tkinter 和 Pillow。

### 2. 安装 Node.js 22

在新机用普通用户安装 Node.js 22，npm 会一起安装。若缺少 `curl`，先运行 `sudo apt update` 和 `sudo apt install -y curl ca-certificates`。[nvm 安装文档](https://github.com/nvm-sh/nvm#installing-and-updating)

```bash
export NVM_DIR="$HOME/.nvm"
curl -fsSL https://raw.githubusercontent.com/nvm-sh/nvm/v0.41.0/install.sh | bash
. "$NVM_DIR/nvm.sh"
nvm install 22
nvm alias default 22
node --version
npm --version
```

### 3. 启动工作台

首次部署时，在项目根目录安装前端依赖。

```bash
npm ci --prefix operator_ui
```

请在工作台设置中填写本机信息，并核对主手标定和串口配置。请勿提交填写后的设备配置或运行记录。模型权重需要单独准备。

用现有的 Conda `base` 环境启动，目录切换到dobot_xtrainer 项目下。运行下面命令行。

```bash
./operator_ui/start_ui.sh
```

在电脑浏览器打开 `http://127.0.0.1:4173/`。启动脚本自动识别项目目录和 `base` 的 Python。

### 4. 接入设备

**采集和推理环境安装**

先安装 Conda，再进入项目根目录执行以下命令。脚本会创建 `dobot_xtrainer` 环境并安装所需依赖。

```bash
bash install_env/install_dobot_xtrainer_env.sh
```

**训练环境安装**

在项目根目录执行以下命令。脚本会创建 `lerobot` 环境并安装本地训练所需依赖。

```bash
bash install_env/install_lerobot_env.sh
```

安装后，在「工作台设置」分别选择两个 Conda 环境目录并保存。工作台会使用所选目录下的 `bin/python`。远程训练环境安装在远程服务器上，并在训练页选择。[采集环境安装脚本](install_env/install_dobot_xtrainer_env.sh) · [LeRobot 环境安装脚本](install_env/install_lerobot_env.sh)

- 数采和推理 Conda 环境选择 `~/miniconda3/envs/dobot_xtrainer`。
- 训练 Conda 环境选择 `~/miniconda3/envs/lerobot`，用于本机训练。

1. **检查机械臂网络。** 当前代码使用左臂 `192.168.5.1`、右臂 `192.168.5.2`。给新机连接机械臂的有线网卡设置同网段的空闲地址，例如 `192.168.5.100/24`。先确认左右控制器均可连接，再启动真机任务。
2. **配置相机和主手。** 在「工作台设置」填写电脑密码及顶、左腕、右腕三路相机序列号，保存到 `dobot_config/dobot_settings.ini`。迁移后核对主手和夹爪的串口配置。使用不同设备时，重新做串口识别和主手标定。先启动相机预览，确认三路画面与名称对应。工作台设置中的空间范围用于采集时的跟随保护，保存后在下次启动采集时读取。

## 平台使用篇

启动工作台后，在浏览器打开 `http://127.0.0.1:4173/`。首次解压后如果提示缺少前端依赖，在项目的 `operator_ui/` 目录执行 `npm ci`，再启动工作台。

下方截图使用示例目录和轨迹。箭头指向对应的输入框和按钮。

### 1. 数据采集

![三路相机预览已打开的数据采集界面，标出串口识别、主手调试、主手标定、保存目录和开始采集](operator_ui/docs/platform-usage/collection.png)

1. 点击「串口识别」。首次接入或更换主手时，先用「主手调试」检查按键，再在「主手标定」中读取并保存偏移量。
2. 「数据集保存目录」选择父目录，单独填写「数据集名称」，再选择采集频率。任务提示词可以留空。轨迹保存到 `父目录/数据集名称/collect_data/`。
3. 点击「启动预览」，顶部、左腕和右腕画面会显示在网页内。点击「开始采集」时，工作台会检查三路相机能否收到新帧。采集期间可随时切换预览，关闭预览后后台继续取帧。
4. 在主手上长按 A 键开启或停止跟随，短按 A 键锁定或解锁，按 B 键开始或结束一条轨迹。轨迹保存后，可以在列表中将它移到回收站。整场采集结束后，点击「停止采集」。

![采集记录列表，箭头指向已保存轨迹的删除图标](operator_ui/docs/platform-usage/collection-records.png)

### 2. 数据转换

![数据转换界面，标出原始目录、输出目录、帧率、开始转换和源轨迹进度](operator_ui/docs/platform-usage/conversion.png)

1. 「原始数据目录」选到 `collect_data/` 这一层，「输出数据集目录」填写一个尚不存在的目录。
2. 按实际采集频率填写帧率，选择动作表示并填写任务文本。多任务按轨迹目录名排序，从第 0 条开始划分范围，每条轨迹分配给一个任务。
3. 点击「开始转换」，在「源轨迹」查看已完成数和总数。完成后会生成 LeRobot v3 数据集，以及 `doc/state_center.json` 和 `doc/replay.jsonl`，分别记录代表性起始位姿和逐帧状态。

### 3. 模型训练

![ACT 本地训练界面，标出策略模型、运行位置、训练数据集、实验名称、启动按钮和训练监控](operator_ui/docs/platform-usage/training.png)

1. 按图选择「ACT」和「本地训练」，训练数据集选到含 `meta/info.json` 的转换数据集根目录。
2. 填写实验名称、输出目录和训练参数，点击「启动训练」。可在训练监控查看步数、Loss 和预计总时长，也可以暂停、继续或终止训练。
3. 走远程训练时，先按部署篇在 GPU 服务器准备项目源码和 `lerobot` 环境。在训练页填写 SSH 连接信息，测试连接后，选择服务器上的 `bin/python`、项目、数据集和输出路径。π0.5 的预训练权重也要放在服务器上。

![远程训练界面，标出 SSH 配置、远程路径、测试连接、上传数据集和下载权重](operator_ui/docs/platform-usage/training-remote.png)

- **上传数据集**：在远程训练区选择本机转换后的数据集，再选远程保存父目录。工作台会在父目录下保存同名文件夹。上传完成后，在「远程数据集目录」中选这个文件夹。
- **下载权重**：在远程训练区选择远程检查点的 `pretrained_model/`，再选本机保存父目录。下载完成后在模型推理页选择保存好的权重目录。已有同名目录时，使用另一个父目录。

### 4. 模型推理

![模型推理界面，标出相机预览、ACT 权重、起始位姿、运行前检查和启动推理](operator_ui/docs/platform-usage/inference.png)

1. 启动相机预览，确认三路画面后，在 ACT 推理配置中选择检查点下的 `pretrained_model/` 目录、设备和频率。
2. 如需先回到数据集起始位姿，可以使用「自动关联数据集起始位姿」，或手动选择与权重匹配的 `doc/state_center.json`。
3. 点击「运行前检查」。检查通过后点击「启动推理」。运行中可暂停、继续或停止。网页目前提供 ACT 真机推理，π0.5 真机推理见下方代码用法。
4. 如需单独回到采集初始化位姿，使用「重置机械臂」。如需复现一条采集轨迹，在「轨迹复现」选择含 `observation/` 的单条轨迹目录，点击「读取轨迹」确认后再开始复现。

![机械臂工具界面，标出重置机械臂、轨迹目录、读取轨迹和开始复现](operator_ui/docs/platform-usage/robot-tools.png)

界面各项功能的详细说明见 [工作台说明](operator_ui/README.md)。

## 代码使用篇

每个终端先进入项目根目录，路径换成项目的实际位置。

```bash
cd /home/dobot/robot_ws/dobot_xtrainer
```

采集、转换、推理和机械臂工具使用 `dobot_xtrainer` 环境。本地训练使用 `lerobot` 环境。按任务选择环境，保存脚本中的参数后直接运行。

```bash
conda activate dobot_xtrainer
```

```bash
conda activate lerobot
```

### 1. 数据采集

直接运行真机脚本前，先停止网页上的真机任务和相机预览，释放设备。接入新设备时，可按需识别串口、调试和标定主手。

**识别串口**

```bash
python data_collection/1_find_port.py
```

**调试主手**

```bash
python data_collection/3_just_buttonA.py
```

**标定主手**

```bash
python data_collection/2_get_offset.py
```

终端一启动双臂服务。

```bash
python data_collection/launch_nodes.py
```

在 [采集脚本](data_collection/run_control.py#L40) 的 `Args` 中修改以下参数，再在终端二启动采集。

![采集脚本的 Args 参数和行号](operator_ui/docs/code-usage/run-control.png)

- `save_data_path` 填保存数据集的父目录，例如 `"/home/dobot/datasets/"`，保留末尾的 `/`。
- `project_name` 填数据集名称，例如 `"xtrainer_raw"`。轨迹会存到 `父目录/数据集名称/collect_data/`。
- `fps` 填采集频率，例如 `25`。`task_prompt` 可以留空。直接运行脚本时，`show_img` 默认为 `True`，在桌面弹出 OpenCV 三路拼接窗口。改为 `False` 可关闭窗口。网页采集时由「启动预览」和「关闭预览」控制 `show_img`。

```bash
python data_collection/run_control.py
```

主手 A、B 键与平台采集时的用法一致。结束后在两个终端分别按 `Ctrl+C`。

### 2. 数据转换

在 [转换脚本](data_collection/convert_xtrainer_lerobot_v3.py#L56) 的 `parse_args()` 中修改参数的默认值。

![转换脚本的输入、输出、帧率和提示词默认值](operator_ui/docs/code-usage/convert-dataset.png)

- `--input` 行的 `Path(...)` 填原始数据的 `collect_data/` 目录。
- `--output` 行的 `Path(...)` 填尚未创建的输出目录。
- `--fps` 的 `default` 填实际采集频率。单任务修改 `--prompt` 的 `default`，填这批轨迹对应的任务文本。

```bash
python data_collection/convert_xtrainer_lerobot_v3.py
```

### 3. 模型训练

在 `lerobot` 环境下训练。`DEFAULT_DATASET` 指向转换后含 `meta/info.json` 的数据集根目录，`DEFAULT_OUTPUT` 指向新的训练输出目录。需要更改批大小或训练步数时，调整 `DEFAULT_BATCH_SIZE` 和 `DEFAULT_STEPS`。

**ACT 训练**

编辑 [ACT 训练脚本](ModelTrain/train_act.py#L13) 开头的默认值。填写绝对路径时，使用 `Path("/实际路径")`。

![ACT 训练脚本的默认数据集、输出目录、批大小和步数](operator_ui/docs/code-usage/train-act.png)

```bash
python ModelTrain/train_act.py
```

**π0.5 训练**

编辑 [π0.5 训练脚本](ModelTrain/train_pi0.5.py#L27) 开头的默认值。`DEFAULT_PRETRAINED` 填 `pi05_base` 权重目录。项目迁移后，把 `TRAINING_DIR` 和 `PROJECT_ROOT` 中的项目路径也改成实际位置。

![π0.5 训练脚本的项目、预训练权重、数据集和输出目录](operator_ui/docs/code-usage/train-pi05.png)

```bash
python ModelTrain/train_pi0.5.py
```

训练保存检查点后，可在对应输出目录的 `checkpoints/last/pretrained_model/` 找到最新权重。

### 4. 模型推理

终端一启动推理双臂服务。开始前确认采集服务和网页相机预览已结束。

```bash
python Run_Inference/launch_nodes_inference.py
```

终端二使用 `dobot_xtrainer` 环境。按权重类型修改对应脚本，保存后启动推理。

**ACT 推理**

在 [ACT 推理脚本](Run_Inference/run_inference_act.py#L24) 的 `INFERENCE_CONFIG` 中，将 `checkpoint` 改成 ACT 的 `pretrained_model/` 目录。`fps` 和 `action_mode` 应与训练数据一致。启用 `reset_to_start` 时，`state_center` 填对应训练数据集的 `doc/state_center.json`。终端没有桌面会话时，将 `show_img` 改为 `False`。

![ACT 推理脚本的权重、频率、动作表示和起始位姿配置](operator_ui/docs/code-usage/inference-act.png)

```bash
python Run_Inference/run_inference_act.py
```

**π0.5 推理**

在 [π0.5 推理脚本](Run_Inference/run_inference_pi05.py#L24) 的 `INFERENCE_CONFIG` 中修改 `checkpoint`、`model_python` 和 `task`，分别填微调后的 `pretrained_model/` 目录、`lerobot` 环境的 `bin/python` 和训练时的任务文本。项目迁移后核对 `PROJECT_ROOT` 和 `camera_config`。训练数据路径变化时，更新 `dataset_root`；`state_center` 留为 `None` 时会从该数据集查找 `doc/state_center.json`。

![π0.5 推理脚本的项目、权重、任务、环境和起始位姿配置](operator_ui/docs/code-usage/inference-pi05.png)

```bash
python Run_Inference/run_inference_pi05.py
```

### 5. 机械臂重置和轨迹复现

结束其他真机任务和独立双臂服务后，按需要执行。

**回到采集初始化位姿**

```bash
python scripts/reset_robot.py
```

**复现一条采集轨迹**

在 [轨迹复现脚本](scripts/replay_trajectory.py#L24) 开头修改 `EPISODE_PATH`，填包含 `observation/` 的单条轨迹目录。

![轨迹复现脚本的 EPISODE_PATH 配置](operator_ui/docs/code-usage/replay-trajectory.png)

```bash
python scripts/replay_trajectory.py
```

项目许可见 [LICENSE](LICENSE)，第三方组件许可见 [THIRD-PARTY-LICENSES](THIRD-PARTY-LICENSES)。
