# audio-analysis

把一段录音（中文或英文的会议、访谈、咨询、播客）扔给 Agent，自动产出同目录、同名前缀的三件套——带发言人区分和时间戳的原文、结构化导读、思维导图 JPG。

转写按语言自动路由：中文走 FunASR `paraformer-zh`，英文走 `faster-whisper`，说话人分离统一由 FunASR `cam++` 提供。导读由 Agent 按 `reference.md` 撰写，思维导图由 `scripts/mindmap.py` 渲染。

## 效果示例

以下结果由本仓库脚本在真实语料上跑出，中文样本的思维导图随仓库提供：

| 语料 | 语言与场景 | 时长 | 产出 |
|------|-----------|------|------|
| 中文双人对谈 | 爬山闲聊 | 6 分 21 秒 | 66 段 / 2 位发言人 |
| 英文双人对谈 | 法庭作证准备 | 25 分 24 秒 | 60 段 / 3 位发言人 |

> 原始音频体积较大，未随仓库分发（见 `.gitignore`）。用你自己的录音跑一次即可复现全部产物。

中文样本产出的思维导图：

![中文样本思维导图](sample-cn_思维导图.jpg)

原文片段（自动区分发言人 + 时间戳）：

```
发言人1   00:01
爱数语音采集十一月三日。哎，小赵，你今天怎么想起来过来爬山呀？

发言人2   00:11
因为今天天气好呀。
```

## 安装路径

把本仓库放到 Agent 能发现的 skills 目录下，目录名保持 `audio-analysis`：

| 环境 | 路径 |
|------|------|
| Cursor 个人 Skill | `~/.cursor/skills/audio-analysis/` |
| 本机 Agent Skill（Windows 常见） | `~/.agents/skills/audio-analysis/` |
| 项目内 Skill | `<项目>/.cursor/skills/audio-analysis/` |

Windows 示例：

```powershell
git clone https://github.com/sayshirak/audio-analysis.git "$env:USERPROFILE\.agents\skills\audio-analysis"
```

macOS / Linux 示例：

```bash
git clone https://github.com/sayshirak/audio-analysis.git ~/.cursor/skills/audio-analysis
```

对 Agent 说「解析这段音频」「转写录音并生成导读」即可触发。也可在对话里写 `/audio-analysis`。

## 环境依赖

- Python 3.10+
- Python 包见 `requirements.txt`（funasr / modelscope / torch / torchaudio / faster-whisper / matplotlib / numpy）

```bash
pip install -U -r requirements.txt
```

`ffmpeg` 不再是必需项：wav/mp3/flac 等常见格式由 `soundfile` 直接解码并重采样到 16 kHz 单声道；只有 `soundfile` 读不了的格式（如部分 m4a）才回退到 ffmpeg。

## 语言路由（自动）

`scripts/transcribe.py` 会先用中文模型探测一小段音频：识别出中文就继续走中文链路，否则自动切到英文链路。两条链路的说话人分离都来自 FunASR 的 cam++。

| 语言 | ASR 引擎 | 说话人分离 |
|------|---------|-----------|
| 中文 | FunASR `paraformer-zh` + `fsmn-vad` + `ct-punc` | cam++ |
| 非中文 | `faster-whisper`（默认 `small`） | cam++ |

可以用环境变量覆盖：

```bash
AUDIO_ASR_ENGINE=funasr python scripts/transcribe.py a.wav     # 强制中文链路
AUDIO_ASR_ENGINE=whisper python scripts/transcribe.py a.wav    # 强制英文链路
AUDIO_LANG=en python scripts/transcribe.py a.wav               # 强制语言判定
AUDIO_WHISPER_SIZE=medium python scripts/transcribe.py a.wav   # 换更大的 whisper 模型
```

为什么要分两条链路：FunASR 的中文模型对英文是无效的，会输出大量幻觉文本；而 Faster-Whisper 的中文标点与说话人分离又不如 FunASR 中文链路。分语言路由后，中英两种语料都能拿到可用结果。

### ffmpeg

- Windows：将 `ffmpeg.exe` 所在目录加入 PATH，或使用 [gyan.dev](https://www.gyan.dev/ffmpeg/builds/) / winget / chocolatey 安装
- macOS：`brew install ffmpeg`
- Linux：`sudo apt install ffmpeg`（或发行版等价命令）

验证：

```bash
ffmpeg -version
python -c "import funasr, torch, matplotlib; print('ok')"
```

## 模型下载

首次运行 `scripts/transcribe.py` 会从 ModelScope 自动下载 FunASR 中文模型，需联网，体积较大（合计约数 GB），请预留磁盘空间。

| 组件 | 模型 ID | 用途 |
|------|---------|------|
| ASR | `paraformer-zh` | 中文语音识别 |
| VAD | `fsmn-vad` | 语音活动检测 |
| 标点 | `ct-punc` | 标点恢复 |
| 说话人 | `cam++` | 说话人分离 |

之后会缓存在本机 ModelScope 目录（常见为 `~/.cache/modelscope/`），不必每次重新下载。FunASR / ModelScope 模型各自有许可证，使用前请自行确认。

## 使用

Agent 会按 `SKILL.md` 执行完整流程。也可手动：

```bash
python scripts/transcribe.py "<音频路径>"
python scripts/transcribe.py "<音频路径>" 2              # 明确 2 人对话
python scripts/transcribe.py "<音频路径>" "<输出目录>" 2
python scripts/mindmap.py outline.json "<输出目录>/{basename}_思维导图.jpg"
```

产物写在音频同目录（也可给转写脚本传第二参数指定输出目录）：

- `{basename}_原文.md`
- `{basename}_导读.md`
- `{basename}_思维导图.jpg`

格式细节见 [reference.md](reference.md)。转写内容可能涉及隐私，请确保你有处理该录音的权限。

## 故障排查

### 代理导致模型下载失败

若环境里设置了 `HTTP_PROXY` / `HTTPS_PROXY`（例如本机代理 `127.0.0.1:7890`），ModelScope 拉取模型可能失败或卡住。运行前临时清除代理：

PowerShell：

```powershell
Remove-Item Env:HTTP_PROXY, Env:HTTPS_PROXY, Env:http_proxy, Env:https_proxy, Env:ALL_PROXY -ErrorAction SilentlyContinue
$env:NO_PROXY = "*"
python scripts/transcribe.py "<音频路径>"
```

bash：

```bash
env -u HTTP_PROXY -u HTTPS_PROXY -u http_proxy -u https_proxy -u ALL_PROXY \
  NO_PROXY='*' python scripts/transcribe.py "<音频路径>"
```

模型已缓存在本地后，一般无需再联网。

### 思维导图中文乱码

`mindmap.py` 会依次尝试：微软雅黑、黑体、Noto Sans CJK SC、苹方。乱码说明系统没有可用中文字体。

- Windows：安装「微软雅黑」或「黑体」（通常已自带）
- macOS：系统自带苹方即可
- Linux：`sudo apt install fonts-noto-cjk`（或安装文泉驿 / 思源黑体）

### 说话人数量不合理

cam++ 有时会把 2 人对话拆成 3 人，或把同一句话切给多人。转写完成后请抽查原文：咨询/访谈类录音通常是 2 人。异常时在 `{basename}_原文.md` 里手动合并发言人编号，并保证全文一致。

若已知为 N 人对话，转写时指定说话人数量（对应 FunASR 的 `preset_spk_num`）：

```bash
python scripts/transcribe.py "<音频路径>" 2
python scripts/transcribe.py "<音频路径>" "<输出目录>" 2
```

### 说话人身份与导读错配

**现象**：导读里两人年龄/职业对调，或问答归属错误（如把 A 的经历写进 B 的发言总结）。

**原因**：cam++ 分段串号（户外/长录音更常见），加上 Agent 按话题猜身份而未核对原文编号。

**处理**：

1. 在 `{basename}_原文.md` 中找年龄、职业、公司等**身份锚点**句
2. 按 `SKILL.md` 第 3 步「发言人身份审核」交叉校验导读，修正 `{basename}_导读.md`
3. 若仅发言人1/2 整组标反，可在导读（及必要时原文）中全局对调编号
4. 2 人对话可重跑转写：`python scripts/transcribe.py "<音频路径>" 2`

### 网络共享路径访问失败

音频在 `\\server\share\...` 上时，脚本支持直接传入；若权限或延迟导致失败，先复制到本地临时目录再转写，再把产物拷回共享目录。

## 已知限制

- **依赖较重**：需安装 torch + FunASR，首次下载模型合计约数 GB，对磁盘和网络有要求
- **主要面向中文音频**：转写模型为 `paraformer-zh`，英文/方言效果会下降
- **导读质量依赖 Agent 模型**：导读、章节、问答由 AI 撰写，模型能力越强产出越好
- **说话人分离偶尔过度分割或串号**：cam++ 可能把 2 人对话拆成 3 人，或段落内编号交替；需人工抽查，导读完成后须做身份审核（见 `SKILL.md` 第 3 步）
- **非实时**：长音频转写耗时较长，适合离线整理而非现场转写

## 仓库结构

```text
audio-analysis/
├── SKILL.md            # Agent 工作流
├── reference.md        # 产物格式规范
├── README.md           # 本文件
├── LICENSE             # MIT
├── requirements.txt
└── scripts/
    ├── transcribe.py   # 转写 + 说话人分离
    └── mindmap.py      # 思维导图渲染
```
