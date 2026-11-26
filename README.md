# 📅 序时 (XuShi) —— 统一全栈仓库

> 本仓库由 `ClassSchedule`（网页 + Android）与 `wx_ClassSchedule`（微信小程序）整合而成：
> **一套 FastAPI 后端同时服务网页端、Android 客户端与微信小程序**；网页与 Android 共用 Vue，微信小程序独立实现界面。

```
xushi/
├── server/                 # 统一 FastAPI 后端（唯一后端，双协议鉴权）
│   ├── app/
│   │   ├── main.py         # 应用装配：中间件、路由注册、静态托管
│   │   ├── settings.py     # 合并配置与启动强校验
│   │   ├── rate_limit.py   # 滑动窗口限流（登录/反馈/管理后台）
│   │   ├── observability.py# 结构化日志
│   │   ├── db/             # 连接池 + 幂等建表/旧库就地升级
│   │   ├── auth/           # JWT(网页) + sessions(小程序) 双通道统一依赖
│   │   ├── routers/        # 按领域拆分的 业务路由模块
│   │   ├── services/       # 导入落库/课表查询/LLM配置/推送/天气/绑定/反馈
│   │   ├── agent/          # 课表 Agent（意图识别 → 技能调度 → 润色）
│   │   ├── channels/       # 微信 ClawBot iLink Worker + 企业微信回调
│   │   ├── excel/parser/html_parser  # Excel/HTML 多格式读取与确定性解析
│   │   └── ai.py adjustment_ai.py    # OpenAI 兼容 AI 解析（支持管理后台动态配置）
│   ├── admin/              # 管理后台静态页（/admin）
│   ├── tests/              # 单元测试与可选 PostgreSQL 集成测试
│   ├── migrations/         # alembic 迁移（0001~0027）
│   ├── deploy/             # Dockerfile + docker-compose（api+worker+db+redis+备份）
│   └── scripts/            # e2e / 备份 / 发版 / A/B 对比脚本
├── frontend/               # Vue3 网页端 + Capacitor Android 工程
├── miniapp/                # 微信小程序
├── data/app_version.json   # Android 版本元数据
└── static/downloads/       # APK 分发目录
```

## 🔑 两端如何共用一个后端

| 能力 | 网页端 / Android | 微信小程序 |
| :--- | :--- | :--- |
| 登录 | `/api/register` `/api/login`（邮箱+密码，JWT） | `/api/auth/wechat`（wx.login code → openid，可撤销会话） |
| 鉴权 | `Authorization: Bearer <JWT>` | `Authorization: Bearer <session token>` |
| 课表/课程/调课/导入/反馈 | 同一套端点、同一套业务规则 | 同一套端点、同一套业务规则 |
| 账号互通（微信同步课表） | 个人中心生成六位绑定码：`POST /api/account/link/code` | 课表助手页输码绑定：`POST /api/account/link`（openid 并入邮箱账号行，两端共用同一份课表，无需同步） |
| 平台专属 | `/api/import-html`、`/api/app/version`、`/downloads` | Agent 绑定与扫码连接 |

统一鉴权依赖 `app/auth/deps.py`：JWT 形态令牌（含两个点）直接无状态校验；
小程序随机令牌查 `sessions` 表（可撤销、有过期）。两类令牌空间不重叠。

## 🚀 本地开发

```bash
# 1. 数据库（任选其一：Docker 或本地 PostgreSQL）
docker run -d --name xushi-pg -e POSTGRES_PASSWORD=postgres \
  -e POSTGRES_DB=xushi_schedule -p 5432:5432 postgres:17-alpine

# 2. 后端
cd server
python -m venv venv && venv/Scripts/activate   # Windows
pip install -r requirements-dev.txt
copy .env.example .env                          # 开发环境默认可用
uvicorn app.main:app --reload --port 8000

# 3. 网页端（Vite 已把 /api 代理到 8000）
cd frontend && npm install && npm run dev

# 4. 小程序：微信开发者工具打开 miniapp/，config.js 的 DEV_API_BASE_URL
#    已指向 http://127.0.0.1:8000，开发工具内用 code=dev 静默登录
```

## 🧪 测试

```bash
cd server
venv/Scripts/python -m pytest tests/ -q        # 单元测试；集成测试按环境变量启用
venv/Scripts/python -m ruff check app tests scripts migrations
```

## 📦 生产部署

```bash
cd server/deploy
cp .env.example .env   # 填写数据库密码、微信凭证、JWT 密钥等
docker compose build && docker compose up -d
```

- 单一 `api` 服务同时承载网页端与小程序（`127.0.0.1:8010`）；
- `weixin-worker` 独立进程运行微信 ClawBot 长轮询；
- `db-backup` 每日全量备份并清理 14 天前的旧文件；
- Nginx 反代示例见 `server/deploy/nginx-api.conf.example`：
  `api.tanzeng.xyz` 与 `wx-api.tanzeng.xyz` 可同时反代到同一服务，
  两个前端的线上配置无需改动。

## 🗄️ 数据库合并策略

`server/app/db/schema.py` 的 `init_db()` 在启动时幂等建表并就地升级旧库：

- **旧网页母版库**（users 表为 email 体系）：自动补 `openid` 等列，`feedback`
  表数据自动迁入 `feedbacks`；
- **旧小程序版库**（users 表为 openid 体系）：自动补 `email/username/password_hash`；
- **全新库**：直接得到完整统一 schema + 演示数据种子。

把 `DATABASE_URL` 指向任意一侧的旧库即可平滑切换，无需手动迁移。

## 架构与运行链路

完整说明见 [docs/architecture.md](docs/architecture.md)。普通浏览器默认展示宣传页；访问 `/?mode=app` 进入课表界面。

Vite 默认代理到 `http://127.0.0.1:8000`，可通过启动环境变量 `VITE_DEV_API_TARGET` 修改。

### Frontend deployment

The default Compose deployment serves the frontend built into the image. Rebuild the API image to publish frontend changes. For host-side hot updates, run `npm ci && npm run build` in `frontend` first, then include `server/deploy/docker-compose.frontend-hot-reload.yml` as a Compose override. An empty host directory must never replace the image assets.

Saving model configuration and testing connections use configured public endpoints. Private or additional endpoints require the comma-separated `LLM_ALLOWED_BASE_URLS` deployment setting. Saving or testing a different URL requires an explicit API key.

Behind a reverse proxy, set `TRUST_PROXY_HEADERS=true` and restrict `TRUSTED_PROXY_CIDRS` to the actual proxy addresses (including the Docker gateway if applicable). The edge Nginx must overwrite `X-Forwarded-For` with `$remote_addr`.

The Compose stack pins its bridge network to `172.30.240.0/24` (gateway `172.30.240.1`) so the host Nginx can address the published API port through a stable gateway. If that range is already taken on the host (`Pool overlaps with other one on this address space`), remove the leftover network or override `XUSHI_DOCKER_SUBNET`, `XUSHI_DOCKER_GATEWAY` and `TRUSTED_PROXY_CIDRS` together.

The admin session-clear action revokes both stored miniapp sessions and older JWTs. JWT authentication now checks a durable per-user revocation boundary; apply database migration `0026_auth_revocation` before starting the updated API.

### 微信死信消息运维

应用 migration `0027_message_dead_letters`（全新库由 `init_db()` 自动建表）。iLink 消息连续失败 3 次后被移入死信：`channel_messages.status='dead_letter'` 并在 `channel_message_dead_letters` 落一条 `resolved_at IS NULL` 的记录，之后游标才允许前进，worker 不会再投递该消息。同步完成通知的领取同样接受死信来源消息，用户仍能收到同步结果。

列出待处理死信（含原始 payload 与最后错误）：

```sql
SELECT account_id, message_id, error, attempts, created_at
FROM channel_message_dead_letters WHERE resolved_at IS NULL ORDER BY created_at;
```

人工重放一条（不回退 bot 游标）：

```bash
docker compose exec api python scripts/replay_weixin_message.py --account <account_id> --message <message_id>
```

重放成功会把死信标记为已解决；重放失败消息会恢复 `dead_letter` 状态、可再次执行重放。保留策略：已解决死信随已完成消息一样保留 30 天，无未解决死信的 `failed`/`dead_letter` 消息行保留 90 天，未解决死信一直保留等待人工处理，均由启动期清理自动执行。

School credential encryption can use a dedicated `ACADEMIC_CREDENTIAL_SECRET` (at least 32 characters). When unset, the first use persists the legacy key as `data/academic/credential.key`, keeping existing ciphertext compatible and future admin-session rotation independent. Back up this private key with the academic data directory. Configure the dedicated secret before saving school credentials; changing it requires re-saving the school connection and login phone. This keeps future admin session rotation independent of school credentials.


管理员在 Web 后台「教务管理 → 学校连接」选择短信验证码或微信扫码登录，沿用同一服务器浏览器和加密会话。首次使用仍需保存学校绑定手机号，用于隔离浏览器资料。短信发送遇到滑块时，在后台验证画面中手动拖动；学校按钮出现倒计时后才提示输入短信码。微信二维码由服务器当前认证页裁剪生成，过期时点击刷新，手机确认后自动验证教务连接。两种方式均需使用预期学校账号；扫码不能保证免除学校后续安全验证。验证画面仅超级管理员可访问，绑定当前登录任务，不缓存；无需部署 VNC。


登录链路恢复规则：人工验证采用实时鼠标事件转发，离开页面或窗口失焦会松开拖动；连续 10 分钟无有效操作才结束本轮登录。短信发送尚未确认时也可提交手机实际收到的验证码，提交失败保留输入，错误验证码可重试，学校明确提示过期后需重新获取。验证画面刷新失败会重试，不直接中断登录；重启维护时记住上次选择的登录方式并恢复加密浏览器会话。后台对登录请求设置 15 秒等待上限，画面请求为 8 秒；这些是后台请求等待上限，不代表学校短信或二维码的有效期。
