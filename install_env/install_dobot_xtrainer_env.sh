#!/usr/bin/env bash
# 从 /home/dobot/miniconda3/envs/dobot_xtrainer 实际环境生成，2026-11-22。
# 自包含版本锁定：Linux x86_64 / Python 3.12.16 / PyTorch 2.15.0 + CUDA 13.2。
# 迁移时携带本脚本及当前项目（包含 ModelTrain/lerobot-main 和 dobot_config/third_party）。
# 数据采集和 ACT 真机推理使用此环境；训练环境 lerobot 单独保留。
set -Eeuo pipefail
trap 'printf "安装/检查失败：第 %s 行。根据上面的报错处理；安装中断可用 --allow-existing 重试。\n" "$LINENO" >&2' ERR

usage() {
    cat <<'HELP'
用法：bash install_env/install_dobot_xtrainer_env.sh [选项]
  --env-name NAME        环境名称，默认 dobot_xtrainer
  --project-dir DIR      Xtrainer 项目目录，默认脚本所在目录的上一级
  --lerobot-dir DIR      LeRobot 0.6.2 源码目录，默认 PROJECT_DIR/ModelTrain/lerobot-main
  --allow-existing       允许向已有的指定环境安装；默认拒绝修改已有环境
  --check-only           只检查指定的已有环境，不安装包、不连接或控制硬件
  --pip-index URL        pip 源，默认清华镜像
  --conda-channel URL    Conda 源，默认清华 conda-forge 镜像
  -h, --help             显示帮助

需要先安装 Conda；需携带当前项目源码（含 ModelTrain/lerobot-main、dobot_config/third_party）。
本脚本复现当前环境的 Conda 包及 pip 包版本，包含三路预览所需的 OpenCV GUI。
不会安装 NVIDIA 驱动，也不自动修改串口权限、udev 规则或机器人网络配置。
镜像缺少锁定版本时可以使用：
  --pip-index https://pypi.org/simple --conda-channel conda-forge
HELP
}

ENV_NAME=dobot_xtrainer
PROJECT_DIR=''
SOURCE_DIR=''
ALLOW_EXISTING=0
CHECK_ONLY=0
PIP_SOURCE=${DOBOT_XTRAINER_PIP_INDEX:-https://pypi.tuna.tsinghua.edu.cn/simple}
CONDA_CHANNEL=${DOBOT_XTRAINER_CONDA_CHANNEL:-https://mirrors.tuna.tsinghua.edu.cn/anaconda/cloud/conda-forge}
while (($#)); do
    case "$1" in
        --env-name|--project-dir|--lerobot-dir|--pip-index|--conda-channel)
            if (($# < 2)) || [[ -z "$2" || "$2" == --* ]]; then
                printf '缺少 %s 的参数值\n' "$1" >&2; exit 2
            fi
            case "$1" in
                --env-name) ENV_NAME=$2 ;;
                --project-dir) PROJECT_DIR=$2 ;;
                --lerobot-dir) SOURCE_DIR=$2 ;;
                --pip-index) PIP_SOURCE=$2 ;;
                --conda-channel) CONDA_CHANNEL=$2 ;;
            esac
            shift 2 ;;
        --allow-existing) ALLOW_EXISTING=1; shift ;;
        --check-only) CHECK_ONLY=1; shift ;;
        -h|--help) usage; exit 0 ;;
        *) printf '未知参数：%s\n' "$1" >&2; usage; exit 2 ;;
    esac
done
[[ "$ENV_NAME" =~ ^[A-Za-z0-9_][A-Za-z0-9_.-]*$ ]] && [[ "$ENV_NAME" != base ]] || {
    printf '请使用有效的非 base 环境名。\n' >&2; exit 2;
}
if [[ $(uname -s) != Linux || $(uname -m) != x86_64 ]]; then
    printf '锁定环境适用于 Linux x86_64，当前平台不匹配。\n' >&2; exit 1
fi
SCRIPT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
PROJECT_DIR=${PROJECT_DIR:-$SCRIPT_DIR/..}
if [[ ! -f "$PROJECT_DIR/data_collection/run_control.py" || ! -d "$PROJECT_DIR/dobot_control" || ! -d "$PROJECT_DIR/dobot_config/third_party" ]]; then
    printf '没有找到完整 Xtrainer 项目，请使用 --project-dir 指定项目目录。\n' >&2; exit 1
fi
PROJECT_DIR=$(cd -- "$PROJECT_DIR" && pwd)
SOURCE_DIR=${SOURCE_DIR:-$PROJECT_DIR/ModelTrain/lerobot-main}
if [[ ! -f "$SOURCE_DIR/pyproject.toml" || ! -d "$SOURCE_DIR/src/lerobot" ]]; then
    printf '没有找到 LeRobot 源码，请使用 --lerobot-dir 指定 lerobot-main。\n' >&2; exit 1
fi
SOURCE_DIR=$(cd -- "$SOURCE_DIR" && pwd)

CONDA_EXE_PATH=${CONDA_EXE:-}
if [[ ! -x "$CONDA_EXE_PATH" ]]; then
    CONDA_EXE_PATH=$(type -P conda || true)
fi
if [[ ! -x "$CONDA_EXE_PATH" ]]; then
    for candidate in "$HOME/miniconda3/bin/conda" "$HOME/anaconda3/bin/conda" "$HOME/miniforge3/bin/conda" /opt/anaconda/bin/conda; do
        if [[ -x "$candidate" ]]; then CONDA_EXE_PATH=$candidate; break; fi
    done
fi
if [[ ! -x "$CONDA_EXE_PATH" ]]; then
    printf '未找到 Conda。请先安装 Miniconda/Miniforge，或设置 CONDA_EXE。\n' >&2; exit 1
fi
eval "$("$CONDA_EXE_PATH" shell.bash hook)"
CONDA_BASE=$("$CONDA_EXE_PATH" info --base)
ENV_PREFIX=$("$CONDA_EXE_PATH" env list --json | "$CONDA_BASE/bin/python" -c '
import json, pathlib, sys
matches = [p for p in json.load(sys.stdin)["envs"] if pathlib.Path(p).name == sys.argv[1]]
if len(matches) > 1:
    raise SystemExit("同名环境存在于多个目录，请先消除环境名歧义。")
print(matches[0] if matches else "")
' "$ENV_NAME")
if [[ -n "$ENV_PREFIX" && "$ALLOW_EXISTING" == 0 && "$CHECK_ONLY" == 0 ]]; then
    printf '环境 %s 已存在，未做修改。检查请加 --check-only；安装更新请加 --allow-existing。\n' "$ENV_NAME" >&2; exit 1
fi
if [[ -z "$ENV_PREFIX" && "$CHECK_ONLY" == 1 ]]; then
    printf '环境 %s 不存在，无法执行 --check-only。\n' "$ENV_NAME" >&2; exit 1
fi

WORK_DIR=$(mktemp -d)
trap 'rm -rf -- "$WORK_DIR"' EXIT
# 根据 conda-meta 记录锁定版本和构建，不依赖旧机器的绝对下载地址。
cat > "$WORK_DIR/conda.lock.txt" <<'LOCKED_CONDA'
_openmp_mutex=4.5=20_gnu
alsa-lib=1.2.16.1=h7cc23a3_1
aom=3.15.3=pl5321h57e6904_0
bzip2=1.0.8=hda65f42_10
ca-certificates=2026.10.23=hbd8a1cb_0
cairo=1.18.6=h3c89d7e_0
dbus=1.16.2=he8c428d_2
ffmpeg=9.0.2=gpl_hac98dcb_908
font-ttf-dejavu-sans-mono=2.37=hab24e00_0
font-ttf-inconsolata=3.000=h77eed37_0
font-ttf-source-code-pro=2.038=h77eed37_0
font-ttf-ubuntu=0.83=h77eed37_4
fontconfig=2.18.4=h4db4eae_0
fonts-conda-ecosystem=1=0
fonts-conda-forge=1=hc364b38_1
freetype=2.14.3=ha770c72_2
fribidi=1.0.18=h7cc23a3_0
gdk-pixbuf=2.44.8=he37c42e_3
glslang=16.6.0=h980caa0_0
gmp=6.3.0=hfd2156b_3
graphite2=1.3.15=h54a6638_1
icu=78.3=py310h44b86e0_2
intel-gmmlib=22.10.2=h7148c6a_0
intel-media-driver=26.1.6=hecca717_0
lame=4.0=h770b6ad_1
lcms2=2.20=h9073bf1_0
ld_impl_linux-64=2.46.1=default_hbd61a6d_103
lerc=4.3.0=he78707d_0
level-zero=1.35.0=h7148c6a_0
libabseil=20260817.0=cxx17_hbb87c76_2
libass=0.17.5=h3b6f6bf_1
libbrotlicommon=1.2.1=h39a168f_1
libbrotlidec=1.2.1=ha411449_1
libbrotlienc=1.2.1=h018ffa1_1
libcap=2.78=h084b8d7_1
libdav1d7=1.5.4=hebe6cf0_4
libdeflate=1.26=h351257e_0
libdovi=3.4.0=h39d0f39_1
libdrm=2.4.129=h7cc23a3_0
libegl=1.7.0=ha4b6fd6_5
libexpat=2.9.0=hd2095e1_0
libffi=3.7.0=h81df57d_1
libflac=1.5.0=he200343_1
libfreetype=2.14.3=ha770c72_2
libfreetype6=2.14.3=h5e6c136_2
libgcc=16.2.0=ha9f2e26_7
libgl=1.7.0=ha4b6fd6_5
libglib=2.90.1=hb382ddc_3
libglvnd=1.7.0=ha4b6fd6_5
libglx=1.7.0=ha4b6fd6_5
libgomp=16.2.0=he0feb66_7
libharfbuzz=15.0.0=h23af247_0
libharfbuzz-devel=15.0.0=h23af247_0
libhwloc=2.15.0=default_hd7c4d0c_1001
libhwy=1.4.0=h57c4cff_2
libiconv=1.18=h0cb94f2_3
libjpeg-turbo=3.2.1=h7cc23a3_0
libjxl=0.13.0=heb2dce7_0
liblzma=5.8.3=hb03c661_1
libnsl=2.0.1=hb9d3cd8_1
libogg=1.3.5=hd0c01bc_1
libopenvino=2026.4.1=hab39aeb_2
libopenvino-auto-batch-plugin=2026.4.1=h7c4c8b8_2
libopenvino-auto-plugin=2026.4.1=h7c4c8b8_2
libopenvino-gguf-frontend=2026.4.1=h7c4c8b8_2
libopenvino-hetero-plugin=2026.4.1=he798987_2
libopenvino-intel-cpu-plugin=2026.4.1=hab39aeb_2
libopenvino-intel-gpu-plugin=2026.4.1=hab39aeb_2
libopenvino-intel-npu-plugin=2026.4.1=hab39aeb_2
libopenvino-ir-frontend=2026.4.1=he798987_2
libopenvino-onnx-frontend=2026.4.1=hff0d05b_2
libopenvino-paddle-frontend=2026.4.1=hff0d05b_2
libopenvino-pytorch-frontend=2026.4.1=h90c3318_2
libopenvino-tensorflow-frontend=2026.4.1=hf340240_2
libopenvino-tensorflow-lite-frontend=2026.4.1=h90c3318_2
libopus=1.6.1=hebe6cf0_1
libpango=1.58.2=hce4e988_3
libpango-devel=1.58.2=h317d9d0_3
libpciaccess=0.19=hb03c661_1
libplacebo=7.387.0=h9669efe_0
libpng=1.6.59=h922cc85_0
libprotobuf=7.35.1=h8a00109_4
libpython=3.12.16=ha57cdbe_0_cpython
librsvg=2.62.4=ha427ee3_0
libsndfile=1.2.2=hbc6d301_3
libsqlite=3.54.1=h13e7031_0
libstdcxx=16.2.0=h934c35e_7
libsystemd0=262.2=h26e0ef7_1
libtiff=4.7.2=h6d37cbf_2
libudev1=262.2=h26e0ef7_1
libunwind=1.8.3=hd2e8b67_1
liburing=2.15=h4dbf13b_0
libusb=1.0.30=h0d1bbbc_1
libuuid=2.42.4=hcfc3c73_1
libva=2.24.1=hb83e432_1
libvorbis=1.3.7=h54a6638_2
libvpl=2.16.0=h54a6638_0
libvpx=1.17.0=hd2095e1_0
libvulkan-loader=1.4.357.0=h0e34353_2
libwebp-base=1.6.0=hd42ef1d_1
libxcb=1.17.0=hb83e432_3
libxcrypt=4.4.38=h280c20c_0
libxkbcommon=1.13.2=h59c2f34_2
libxml2=2.15.4=h7df9aa5_1
libxml2-16=2.15.4=hf3af7cc_1
libzlib=1.3.2=h25fd6f3_3
mpg123=1.33.7=h877a99e_1
ncurses=6.6=hdb14827_1
ocl-icd=2.3.4=hb03c661_1
opencl-headers=2025.06.13=hecca717_0
openh264=2.7.0=h8c49934_0
openssl=3.6.5=h781a0a9_0
packaging=26.3=pyhc364b38_0
pango=1.58.2=h2f58602_3
pcre2=10.49=h8b3dc9c_0
pixman=0.46.4=h54a6638_3
pthread-stubs=0.4=h7cc23a3_1004
pugixml=1.15=h3f63f65_0
pulseaudio-client=17.0=hb10c1b2_4
python=3.12.16=h5f976f7_0_cpython
readline=8.3=hd6e31c0_1
sdl2=2.32.56=hee9eb32_1
sdl3=3.4.20=h8e1bbd5_2
setuptools=84.2.1=pyhe730653_0
shaderc=2026.4=hcebf71c_1
snappy=1.3.1=h7edda9a_1
spirv-tools=2026.4=h7148c6a_2
svt-av1=4.3.0=hd2095e1_0
tbb=2023.1.0=haa8c3ee_4
tk=8.6.13=noxft_h1df4ec4_4
tzdata=2026e=h5d301ff_0
wayland=1.26.0=hc1c935e_2
wayland-protocols=1.50=hd8ed1ab_0
wheel=0.48.0=pyhd8ed1ab_0
x264=1!164.3095=pl5321h63c0a64_3
x265=3.5=h73f68a7_4
xkeyboard-config=2.48=hebe6cf0_1
xorg-libice=1.1.2=h280c20c_0
xorg-libsm=1.2.6=h0d788c3_1
xorg-libx11=1.8.14=hb83e432_0
xorg-libxau=1.0.12=h7cc23a3_2
xorg-libxcursor=1.2.3=h7cc23a3_1
xorg-libxdmcp=1.1.5=h7cc23a3_2
xorg-libxext=1.3.7=h7cc23a3_1
xorg-libxfixes=6.0.2=h7cc23a3_1
xorg-libxi=1.8.4=h7cc23a3_0
xorg-libxrandr=1.5.5=h7cc23a3_1
xorg-libxrender=0.9.13=h7cc23a3_0
xorg-libxscrnsaver=1.2.4=hb9d3cd8_0
xorg-libxtst=1.2.6=h7cc23a3_0
zstd=1.5.7=hb78ec9c_7
LOCKED_CONDA
cat > "$WORK_DIR/requirements.lock.txt" <<'LOCKED_REQUIREMENTS'
accelerate==1.15.0
aiohappyeyeballs==2.7.1
aiohttp==3.14.5
aiosignal==1.4.0
anyio==4.16.0
attrs==26.1.0
av==15.1.0
brotli==1.2.1
certifi==2026.10.23
charset-normalizer==3.5.2
click==8.5.0
cloudpickle==3.1.2
cmake==4.1.3
contourpy==1.4.0
cuda-bindings==13.4.4
cuda-pathfinder==1.8.5
cuda-toolkit==13.2.2
cycler==0.12.1
datasets==5.1.0
dill==0.4.1
docstring_parser==0.18.0
draccus==0.11.6
einops==0.8.2
Farama-Notifications==0.0.6
filelock==4.2.9
fonttools==4.68.0
frozenlist==1.8.0
fsspec==2026.7.0
gymnasium==1.4.0
h11==0.16.0
h5py==3.16.0
hf-xet==1.8.0
httpcore2==2.16.0
httptools==0.9.0
httpx2==2.16.0
huggingface_hub==2.4.0
idna==3.20
Jinja2==3.1.6
jsonlines==4.0.0
kiwisolver==1.5.1
markdown-it-py==4.3.0
MarkupSafe==3.0.4
matplotlib==3.11.2
mdurl==0.1.2
mergedeep==1.3.4
mpmath==1.3.0
multidict==7.2.1
multiprocess==0.70.19
mypy_extensions==1.2.0
networkx==3.7
numpy==2.2.6
nvidia-cublas==13.4.1.3
nvidia-cuda-cccl==13.3.5.0.6
nvidia-cuda-cupti==13.2.86
nvidia-cuda-nvrtc==13.2.86
nvidia-cuda-runtime==13.2.86
nvidia-cudnn-cu13==9.26.0.51
nvidia-cufft==12.2.0.57
nvidia-cufile==1.17.1.22
nvidia-cusolver==12.2.0.11
nvidia-cusparse==12.7.10.12
nvidia-cusparselt-cu13==0.8.1
nvidia-ml-py==13.615.71
nvidia-nccl-cu13==2.30.7
nvidia-nvjitlink==13.5.37
nvidia-nvshmem-cu13==3.7.2
nvidia-nvtx==13.2.86
opencv-python==4.13.0.92
opencv-python-headless==4.13.0.92
orjson==3.13.0
packaging==26.3
pandas==2.3.3
pillow==13.0.0
pip==26.3
propcache==0.5.4
psutil==7.2.2
pyarrow==26.0.1
Pygments==2.21.0
pyparsing==3.3.3
pyrealsense2==2.59.2.11152
pyserial==3.5
python-dateutil==4.0.0
python-dotenv==1.2.4
python-multipart==0.0.33
pytz==2026.6
PyYAML==6.0.3
pyzmq==27.3.0
requests==2.34.2
rich==15.0.0
safetensors==0.8.0
setuptools==84.2.1
shtab==1.13.0
starlette==1.10.0
sympy==1.14.0
termcolor==3.3.0
toml==0.10.2
torch==2.15.0
torchcodec==0.17.0
torchvision==0.29.2
tqdm==4.70.1
trackio==0.45.0
triton==3.9.0
truststore==0.10.5
typing_extensions==4.16.0
typing-inspect==0.9.0
tyro==0.8.8
tzdata==2026.6
urllib3==2.8.0
uvicorn==0.54.0
uvloop==0.23.0
watchfiles==1.3.0
websockets==17.4
wheel==0.48.0
xxhash==4.0.2
yarl==1.25.1
LOCKED_REQUIREMENTS

if [[ "$CHECK_ONLY" == 0 ]]; then
    # 只作用于指定环境；不修改全局镜像设置或另一个训练环境。
    if [[ -n "$ENV_PREFIX" ]]; then
        conda install -p "$ENV_PREFIX" --override-channels -c "$CONDA_CHANNEL" \
            --file "$WORK_DIR/conda.lock.txt" pip -y
    else
        conda create -n "$ENV_NAME" --override-channels -c "$CONDA_CHANNEL" \
            --file "$WORK_DIR/conda.lock.txt" pip -y
    fi
fi
if [[ -n "$ENV_PREFIX" ]]; then
    conda activate "$ENV_PREFIX"
else
    conda activate "$ENV_NAME"
fi
python - "$SOURCE_DIR" <<'CHECK_SOURCE'
import sys, tomllib
from pathlib import Path
info = tomllib.loads((Path(sys.argv[1]) / 'pyproject.toml').read_text())['project']
if info.get('name') != 'lerobot' or info.get('version') != '0.6.2':
    raise SystemExit('需要与原环境一致的 LeRobot 0.6.2 源码。')
CHECK_SOURCE

if [[ "$CHECK_ONLY" == 0 ]]; then
    python -m pip --isolated install --index-url "$PIP_SOURCE" --timeout 120 --retries 5 \
        'pip==26.3' 'setuptools==84.2.1' 'wheel==0.48.0'
    # 完整 pip 快照；不额外拉入未锁定依赖，下面用 pip check 检查完整性。
    python -m pip --isolated install --index-url "$PIP_SOURCE" --timeout 120 --retries 5 \
        --no-deps -r "$WORK_DIR/requirements.lock.txt"
    python -m pip --isolated install --index-url "$PIP_SOURCE" --timeout 120 --retries 5 \
        --no-deps --no-build-isolation -e "$SOURCE_DIR"
    # 当前环境保留了 LeRobot 要求的 headless 包元数据和 GUI 包。
    # 两者共享 cv2 文件，必须最后安装 GUI 版本，确保 cv2.imshow 可用。
    python -m pip --isolated install --index-url "$PIP_SOURCE" --timeout 120 --retries 5 \
        --force-reinstall --no-deps 'opencv-python==4.13.0.92'
fi

python -m pip check
ffmpeg -version | sed -n '1p'
python - "$PROJECT_DIR" "$SOURCE_DIR" "$WORK_DIR/requirements.lock.txt" <<'VERIFY'
import importlib
import platform
import re
import sys
from importlib.metadata import version
from pathlib import Path

project, source, lock = map(Path, sys.argv[1:])
errors = []
for entry in lock.read_text().splitlines():
    name, expected = entry.split('==', 1)
    try:
        actual = version(name)
    except importlib.metadata.PackageNotFoundError:
        errors.append(f'{name}: 未安装，要求 {expected}')
        continue
    if actual != expected:
        errors.append(f'{name}: 当前 {actual}，要求 {expected}')
if platform.python_version() != '3.12.16':
    errors.append(f'Python: 当前 {platform.python_version()}，要求 3.12.16')
if version('lerobot') != '0.6.2':
    errors.append('LeRobot 必须为 0.6.2')
if errors:
    raise SystemExit('版本检查失败：\n' + '\n'.join(errors))

sys.path.insert(0, str(project))
sys.path.insert(0, str(source / 'src'))
import cv2
import numpy
import torch, torchvision
import pyrealsense2, serial, zmq, tyro, h5py
import av, datasets, safetensors
import lerobot
from lerobot.policies.act.modeling_act import ACTPolicy
from lerobot.policies.factory import make_pre_post_processors
from dobot_config.third_party.DynamixelSDK.python.src.dynamixel_sdk.port_handler import PortHandler
from dobot_config.third_party.feetech.scservo_sdk.port_handler import PortHandler as FeetechPortHandler
# 仅导入项目入口，不执行 main、不创建相机、串口或机器人连接。
for module in ('data_collection.launch_nodes', 'data_collection.run_control', 'Run_Inference.run_inference_act'):
    if module != 'Run_Inference.run_inference_act' or (project / 'Run_Inference/run_inference_act.py').is_file():
        importlib.import_module(module)
gui = re.search(r'^\s*GUI:\s*(.+)$', cv2.getBuildInformation(), re.MULTILINE)
if gui is None or gui.group(1).strip().upper() == 'NONE':
    raise SystemExit('OpenCV 未启用 GUI；需最后安装 opencv-python，才能显示相机窗口。')
if torch.version.cuda != '13.2':
    raise SystemExit(f'PyTorch CUDA runtime 为 {torch.version.cuda}，要求 13.2。')
print('Python:', platform.python_version())
print('LeRobot:', version('lerobot'), lerobot.__file__)
print('PyTorch:', torch.__version__, 'CUDA runtime:', torch.version.cuda)
print('OpenCV:', cv2.__version__, 'GUI:', gui.group(1).strip())
print('RealSense:', version('pyrealsense2'), 'serial:', version('pyserial'), 'ZMQ:', version('pyzmq'))
print('CUDA 可用:', torch.cuda.is_available())
if torch.cuda.is_available():
    print('GPU:', torch.cuda.get_device_name(0))
    # 验证基本 GPU 运算，不加载权重，也不发送硬件动作。
    a = torch.ones((16, 16), device='cuda')
    assert float((a @ a)[0, 0]) == 16.0
else:
    print('CPU 依赖检查通过；CUDA 推理需主机提供兼容的 NVIDIA 驱动和 GPU。')
print('版本锁定、ACT/采集入口导入、两套串口 SDK 及 OpenCV GUI 构建检查通过。')
VERIFY
if [[ "$CHECK_ONLY" == 1 ]]; then
    printf '\n环境 %s 检查完成，未安装包或操作硬件。\n' "$ENV_NAME"
else
    printf '\n安装完成。后续执行：\n  conda activate %s\n  cd %q\n' "$ENV_NAME" "$PROJECT_DIR"
    printf '  python data_collection/launch_nodes.py\n'
    printf '另一个终端激活同一环境后运行：\n'
    printf '  python data_collection/run_control.py       # 数据采集\n'
    printf '或：\n  python Run_Inference/run_inference_act.py  # ACT 推理\n'
    printf '\n真机使用前，按目标电脑配置串口/相机访问权限、机器人网络和 dobot_settings.ini。\n'
fi
