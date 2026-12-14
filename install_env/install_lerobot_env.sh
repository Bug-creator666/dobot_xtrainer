#!/usr/bin/env bash
# 从 /opt/anaconda/envs/lerobot 实际环境生成，2026-11-19。
# 自包含版本锁定；迁移时携带本脚本和当前 ModelTrain/lerobot-main 源码。
# 适用于 Linux x86_64；Python 3.12.16 / torch 2.15.0 (CUDA 13.2)。
set -Eeuo pipefail
trap 'printf "安装失败：第 %s 行。修复报错后，可使用 --allow-existing 重试。\n" "$LINENO" >&2' ERR

usage() {
    cat <<'HELP'
用法：bash install_env/install_lerobot_env.sh [选项]
  --env-name NAME        环境名称，默认 lerobot
  --lerobot-dir DIR      LeRobot 源码目录（包含 pyproject.toml）
  --allow-existing       允许在已有的指定环境中安装；默认拒绝修改已有环境
  --pip-index URL        pip 源，默认清华镜像
  --conda-channel URL    Conda 源，默认清华 conda-forge 镜像
  -h, --help            显示帮助

需要先安装 Conda；脚本不会安装或更改 NVIDIA 驱动。
默认复现当前训练/离线推理环境，不包含额外的 Xtrainer 硬件依赖。
若镜像缺少锁定版本，可使用：
  --pip-index https://pypi.org/simple --conda-channel conda-forge
HELP
}

ENV_NAME=lerobot
SOURCE_DIR=''
ALLOW_EXISTING=0
PIP_SOURCE=${LEROBOT_PIP_INDEX:-https://pypi.tuna.tsinghua.edu.cn/simple}
CONDA_CHANNEL=${LEROBOT_CONDA_CHANNEL:-https://mirrors.tuna.tsinghua.edu.cn/anaconda/cloud/conda-forge}
while (($#)); do
    case "$1" in
        --env-name|--lerobot-dir|--pip-index|--conda-channel)
            if (($# < 2)) || [[ -z "$2" ]]; then
                printf '缺少 %s 的参数值\n' "$1" >&2; exit 2
            fi
            case "$1" in
                --env-name) ENV_NAME=$2 ;;
                --lerobot-dir) SOURCE_DIR=$2 ;;
                --pip-index) PIP_SOURCE=$2 ;;
                --conda-channel) CONDA_CHANNEL=$2 ;;
            esac
            shift 2 ;;
        --allow-existing) ALLOW_EXISTING=1; shift ;;
        -h|--help) usage; exit 0 ;;
        *) printf '未知参数：%s\n' "$1" >&2; usage; exit 2 ;;
    esac
done
[[ "$ENV_NAME" =~ ^[A-Za-z0-9_][A-Za-z0-9_.-]*$ ]] && [[ "$ENV_NAME" != base ]] || {
    printf '请使用有效的非 base 环境名。\n' >&2; exit 2;
}
if [[ $(uname -s) != Linux || $(uname -m) != x86_64 ]]; then
    printf '本脚本锁定的是 Linux x86_64 环境，当前平台不匹配。\n' >&2; exit 1
fi
SCRIPT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
if [[ -z "$SOURCE_DIR" ]]; then
    for candidate in "$SCRIPT_DIR/../ModelTrain/lerobot-main" "$SCRIPT_DIR/ModelTrain/lerobot-main" "$SCRIPT_DIR/dobot_xtrainer/ModelTrain/lerobot-main"; do
        if [[ -f "$candidate/pyproject.toml" && -d "$candidate/src/lerobot" ]]; then
            SOURCE_DIR=$candidate; break
        fi
    done
fi
if [[ ! -f "$SOURCE_DIR/pyproject.toml" || ! -d "$SOURCE_DIR/src/lerobot" ]]; then
    printf '没有找到 lerobot-main 源码，请传入 --lerobot-dir /实际路径/lerobot-main\n' >&2; exit 1
fi
SOURCE_DIR=$(cd -- "$SOURCE_DIR" && pwd)

CONDA_EXE_PATH=${CONDA_EXE:-}
if [[ ! -x "$CONDA_EXE_PATH" ]]; then
    CONDA_EXE_PATH=$(type -P conda || true)
fi
if [[ ! -x "$CONDA_EXE_PATH" ]]; then
    for candidate in /opt/anaconda/bin/conda "$HOME/miniconda3/bin/conda" "$HOME/anaconda3/bin/conda" "$HOME/miniforge3/bin/conda"; do
        if [[ -x "$candidate" ]]; then CONDA_EXE_PATH=$candidate; break; fi
    done
fi
if [[ ! -x "$CONDA_EXE_PATH" ]]; then
    printf '未找到 Conda。请先安装 Miniconda/Miniforge，或设置 CONDA_EXE。\n' >&2; exit 1
fi
eval "$("$CONDA_EXE_PATH" shell.bash hook)"
CONDA_BASE=$("$CONDA_EXE_PATH" info --base)
ENV_EXISTS=$("$CONDA_EXE_PATH" env list --json | "$CONDA_BASE/bin/python" -c '
import json, pathlib, sys
name = sys.argv[1]
print(int(any(pathlib.Path(p).name == name for p in json.load(sys.stdin)["envs"])))
' "$ENV_NAME")
if [[ "$ENV_EXISTS" == 1 && "$ALLOW_EXISTING" == 0 ]]; then
    printf '环境 %s 已存在，未做修改。若需更新，添加 --allow-existing。\n' "$ENV_NAME" >&2; exit 1
fi
# --override-channels 避免引入 defaults 及其 ToS；不会修改全局镜像配置。
if [[ "$ENV_EXISTS" == 1 ]]; then
    conda install -n "$ENV_NAME" --override-channels -c "$CONDA_CHANNEL" \
        python=3.12.16 ffmpeg=9.0.2 pip -y
else
    conda create -n "$ENV_NAME" --override-channels -c "$CONDA_CHANNEL" \
        python=3.12.16 ffmpeg=9.0.2 pip -y
fi
conda activate "$ENV_NAME"
python - "$SOURCE_DIR" <<'CHECK_SOURCE'
import sys, tomllib
from pathlib import Path
info = tomllib.loads((Path(sys.argv[1]) / 'pyproject.toml').read_text())['project']
if info.get('name') != 'lerobot' or info.get('version') != '0.6.2':
    raise SystemExit('需要与原环境一致的 LeRobot 0.6.2 源码。')
CHECK_SOURCE

WORK_DIR=$(mktemp -d)
trap 'rm -rf -- "$WORK_DIR"' EXIT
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
draccus==0.11.6
einops==0.8.2
Farama-Notifications==0.0.6
filelock==4.2.9
fonttools==4.68.0
frozenlist==1.8.0
fsspec==2026.7.0
gymnasium==1.4.0
h11==0.16.0
hf-xet==1.8.0
httpcore2==2.16.0
httptools==0.9.0
httpx2==2.16.0
huggingface_hub==2.4.0
idna==3.20
Jinja2==3.1.6
jsonlines==4.0.0
kiwisolver==1.5.1
MarkupSafe==3.0.4
matplotlib==3.11.2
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
opencv-python-headless==4.13.0.92
orjson==3.13.0
packaging==26.3
pandas==2.3.3
pillow==13.0.0
pip==26.3
propcache==0.5.4
psutil==7.2.2
pyarrow==26.0.1
pyparsing==3.3.3
python-dateutil==4.0.0
python-dotenv==1.2.4
python-multipart==0.0.33
pytz==2026.6
PyYAML==6.0.3
requests==2.34.2
safetensors==0.8.0
setuptools==84.2.1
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
typing-inspect==0.9.0
typing_extensions==4.16.0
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

# pip/setuptools/wheel 先准备好，之后安装完整版本锁定列表。
python -m pip --isolated install --index-url "$PIP_SOURCE" --timeout 120 --retries 5 \
    'pip==26.3' 'setuptools==84.2.1' 'wheel==0.48.0'
python -m pip --isolated install --index-url "$PIP_SOURCE" --timeout 120 --retries 5 \
    -r "$WORK_DIR/requirements.lock.txt"
# 本地源码按原环境的 editable 方式安装，避免依赖解析替换锁定版本。
python -m pip --isolated install --index-url "$PIP_SOURCE" --no-deps --no-build-isolation -e "$SOURCE_DIR"
python -m pip check
ffmpeg -version | sed -n '1p'
python - <<'VERIFY'
import sys
import torch, torchvision, av, datasets, numpy, lerobot
from importlib.metadata import version
from lerobot.policies.act.modeling_act import ACTPolicy
print('Python:', sys.version.split()[0])
print('LeRobot:', version('lerobot'), lerobot.__file__)
print('PyTorch:', torch.__version__, 'CUDA runtime:', torch.version.cuda)
print('torchvision:', torchvision.__version__)
print('CUDA 可用:', torch.cuda.is_available())
if torch.cuda.is_available():
    print('GPU:', torch.cuda.get_device_name(0))
else:
    print('当前未检测到可用 GPU；环境已安装，CUDA 推理需要主机提供兼容的 NVIDIA 驱动。')
print('ACT、PyAV、datasets、NumPy 导入通过。')
VERIFY
printf '\n安装完成。之后在终端执行：\n  conda activate %s\n' "$ENV_NAME"
