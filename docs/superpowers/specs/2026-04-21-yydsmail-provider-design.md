# YYDS Mail Provider 接入设计

- 日期：2026-04-21
- 仓库：`D:\master\tavily-key-generator`
- 目标：在现有 `cloudflare` / `duckmail` 之外，新增独立 `yydsmail` 邮箱 provider，接入官方 API Key 模式的公开 API。

## 1. 背景

当前项目已经具备统一邮箱抽象层：

- `config.py`：读取环境变量、provider 配置和占位符校验。
- `mail_provider.py`：统一创建邮箱、轮询验证码/验证链接、按 provider 读消息。
- `run.py`：启动台交互、运行时配置校验、域名选择、任务执行。

本次需求是在不破坏现有 `cloudflare` / `duckmail` 流程的前提下，新增一个独立 `EMAIL_PROVIDER=yydsmail`，用于：

- 使用现有 API Key 调用 YYDS Mail 官方公开 API；
- 动态拉取可用域名；
- 支持启动时手动选择某个固定域名，或选择“随机域名”模式；
- 当选择“随机域名”模式时，每创建一个邮箱都重新随机一次；
- 保持当前项目对 `tavily` / `firecrawl` / `exa` 三种注册流程的兼容。

## 2. 已确认的范围

### 2.1 目标

1. 新增独立 `yydsmail` provider。
2. 使用现有 API Key 调用公开 API，不使用匿名首页 bridge。
3. 只支持固定域名模式，不接入 wildcard / child-domain 模式。
4. 域名来源为运行时动态拉取，而不是 `.env` 静态维护。
5. 启动时支持：
   - 选择具体域名；
   - 选择“随机域名（每创建一个邮箱都重新随机）”。
6. 保持当前 CLI 的整体使用习惯和代码结构，优先小改动接入。

### 2.2 非目标

1. 不接入 JWT 登录流。
2. 不接入 `/v1/me/domains*`、DNS 管理、wildcard 规则等 owner 管理接口。
3. 不做 provider 架构大重构（如全面改造成类/适配器体系）。
4. 不引入独立旁路脚本替代主流程。

## 3. 设计原则

1. **新增能力，不破坏现有行为**  
   `cloudflare` 与 `duckmail` 的现有使用方式和校验逻辑应保持兼容。

2. **最小改动面**  
   优先在现有分支结构上扩展 `yydsmail`，避免本次任务演变为 provider 重构。

3. **运行时动态获取域名**  
   YYDS Mail 域名列表依赖远端接口，不能照搬当前静态 `.env` 域名策略。

4. **错误可诊断**  
   尽量基于结构化错误信息抛出清晰异常，避免只输出模糊失败。

5. **测试优先覆盖 HTTP 行为分支**  
   单测应通过 mock 请求覆盖关键逻辑，而不是依赖真实 API Key。

## 4. 配置设计

### 4.1 新增环境变量

在 `config.py` 和 `.env.example` 中新增：

- `YYDSMAIL_API_URL`  
  默认值：`https://maliapi.215.im/v1`
- `YYDSMAIL_API_KEY`

### 4.2 provider 值扩展

- `EMAIL_PROVIDER` 新增合法值：`yydsmail`
- `SUPPORTED_EMAIL_PROVIDERS` 从 `("cloudflare", "duckmail")` 扩展为：
  - `("cloudflare", "duckmail", "yydsmail")`

### 4.3 占位符校验

在 `PLACEHOLDER_ENV_VALUES` 中新增：

- `YYDSMAIL_API_URL`
- `YYDSMAIL_API_KEY`

这样 `validate_runtime_config()` 能像现有 provider 一样，对空值和示例占位符做统一拦截。

## 5. Provider 设计

## 5.1 新增缓存和辅助状态

在 `mail_provider.py` 中新增：

- `_YYDSMAIL_DOMAIN_CACHE = None`
- `_YYDSMAIL_MAILBOX_CACHE = {}`
- `_RANDOM_DOMAIN_SENTINEL = "__RANDOM__"`

用途如下：

- 域名缓存：避免同一轮运行中重复频繁请求域名列表。
- 邮箱上下文缓存：保存邮箱地址、账户 ID、临时 token 等信息，供后续拉消息复用。
- 随机域名哨兵值：表示用户选择的是“每次创建时重新随机域名”模式，而不是某个固定域名。

## 5.2 域名获取

新增函数建议：

- `_yydsmail_request(method, path, *, use_api_key=True, bearer_token=None, **kwargs)`
- `_yydsmail_domains(force_refresh=False)`

行为约束：

1. 使用 `YYDSMAIL_API_URL` 拼接接口路径。
2. 默认使用 `X-API-Key` 认证。
3. `GET /domains` 返回的 `data` 数组中提取 `domain` 字段。
4. 只保留可用域名；若接口返回空列表，抛出明确异常。
5. 首次调用缓存结果；必要时支持强制刷新。

## 5.3 域名选择语义

### 固定域名模式

如果用户在启动台选择某个具体域名：

- `set_selected_domain(domain)` 保存该域名；
- 本轮运行内所有 `create_email()` 均复用该域名。

### 随机域名模式

如果用户在启动台选择“随机域名”：

- `set_selected_domain(_RANDOM_DOMAIN_SENTINEL)`；
- `create_email()` 每次执行时重新从当前域名列表随机选择一个可用域名；
- 随机过程不缓存“本轮结果”，而是每个邮箱单独抽样；
- 域名列表本身可以缓存，但选择结果不能复用。

## 5.4 创建邮箱

新增函数建议：

- `_create_yydsmail_mailbox(password, prefix)`

核心行为：

1. 生成 `localPart`，格式复用当前项目风格，例如：
   - `tavily-xxxx`
   - `fc-xxxx`
   - `exa-xxxx`
2. 根据当前选择模式确定 `domain`：
   - 固定域名：使用已选域名；
   - 随机域名：从当前域名集合中随机抽取一个。
3. 调用 YYDS Mail 创建邮箱接口。
4. 将响应中的邮箱上下文写入 `_YYDSMAIL_MAILBOX_CACHE[email]`。

### 请求体约束

本次明确只走固定域名模式，因此请求体不包含 `subdomain`，只包含：

- `localPart`
- `domain`

不使用 wildcard 强制接口，不接入 child-domain。

### 返回值

`create_email(service=...)` 继续保持现有对外契约：

- 返回 `(email, password)`

这样无需修改调用注册逻辑的各服务实现。

## 5.5 消息轮询

YYDS Mail 需要支持两类现有消费方式：

1. `get_verification_link(email, timeout=...)`
2. `get_email_code(email, timeout=..., service=...)`

为此新增：

- `_yydsmail_iter_messages(email)`
- `_yydsmail_message_detail(message_id, email, token_ctx)`

### 建议流程

1. 先获取该邮箱的上下文缓存。
2. 认证优先级：
   - 优先使用创建邮箱时返回的 temp token；
   - 如果没有 temp token，则回退为 `X-API-Key`；
   - 如果 temp token 失效且接口允许，则尝试刷新一次 token 后重试；
   - 仍失败则抛出带上下文的异常。
3. 先请求消息列表。
4. 对列表中的每条消息，再请求消息详情。
5. 将详情对象统一喂给现有的 `_extract_verification_link()` / `_extract_email_code()`。

### 兼容要求

- 保持 `_poll_mailbox()` 的统一轮询逻辑不变；
- 保持 `get_verification_link()` / `get_email_code()` 的对外调用方式不变；
- 若某条消息详情拉取失败，不应导致整个轮询立即崩溃；可跳过该条并继续，除非认证上下文整体失效。

## 5.6 错误处理

YYDS Mail 分支要把以下错误区别开来：

1. `YYDSMAIL_API_URL` / `YYDSMAIL_API_KEY` 未配置
2. 域名列表为空
3. 域名列表接口失败
4. 创建邮箱失败
5. 邮箱上下文不存在（例如进程重启后直接查信）
6. 拉消息认证失败
7. 消息详情接口失败
8. 轮询超时

输出要求：

- 尽量在 `RuntimeError` 或日志中说明当前 provider、邮箱地址、失败动作；
- 能用结构化错误码时优先基于错误码判断；
- 不把接口原始异常直接吞掉。

## 6. CLI 与交互设计

## 6.1 `validate_runtime_config()`

`run.py` 中扩展 provider 校验逻辑：

- 当 `EMAIL_PROVIDER == "yydsmail"` 时，必填项为：
  - `YYDSMAIL_API_URL`
  - `YYDSMAIL_API_KEY`
- 不再要求 `.env` 预先填写邮箱域名列表。

### provider 摘要展示

运行摘要增加 `yydsmail` 分支，显示：

- 当前 provider：`yydsmail`
- API：是否已配置
- 域名来源：运行时动态拉取

## 6.2 `prompt_domain_choice()`

现有 `prompt_domain_choice()` 依赖 `get_configured_domains()`。本次调整为：

1. `yydsmail` provider 下，由 `get_configured_domains()` 动态返回远端域名列表。
2. 当列表长度大于 1 时，菜单除了具体域名，还要追加：
   - `N+1. 随机域名（每创建一个邮箱都重新随机）`
3. 用户选择随机项后：
   - 设置 `_RANDOM_DOMAIN_SENTINEL`
   - 在 CLI 中打印明确提示，而不是打印哨兵值本身。

## 6.3 域名显示

避免 `get_active_domain()` 在随机模式下把内部哨兵字符串暴露到 UI。可采用以下任一方式：

- 新增辅助函数返回显示文本；
- 或在 `run.py` 打印前判断哨兵值并转换为自然语言。

推荐第二种，改动更小。

## 7. 代码修改范围

### 7.1 `config.py`

- 新增 YYDS Mail 配置项
- 更新 `SUPPORTED_EMAIL_PROVIDERS`
- 更新占位符常量

### 7.2 `mail_provider.py`

- 新增 YYDS Mail 请求封装
- 新增域名拉取与缓存
- 新增随机域名选择逻辑
- 新增创建邮箱逻辑
- 新增消息列表/详情拉取逻辑
- 将 `get_configured_domains()`、`get_active_domain()` 等函数扩展到 `yydsmail`

### 7.3 `run.py`

- 扩展运行时配置校验
- 扩展 provider 摘要显示
- 扩展域名选择交互

### 7.4 `.env.example`

- 新增 `YYDSMAIL_API_URL`
- 新增 `YYDSMAIL_API_KEY`
- 说明 `yydsmail` 域名来自运行时接口拉取，不需要手工维护域名列表

### 7.5 文档

- `README.md`
- `README_EN.md`

至少补充：

- 如何启用 `EMAIL_PROVIDER=yydsmail`
- 需要配置哪些环境变量
- 域名选择模式说明
- 随机域名模式的行为说明

## 8. 测试设计

## 8.1 配置测试

在现有 `tests/test_config_placeholders.py` 基础上补充：

- `YYDSMAIL_API_URL` 占位符识别
- `YYDSMAIL_API_KEY` 占位符识别
- 真实值不被误判为占位符

## 8.2 `run.py` 测试

建议新增或扩展测试覆盖：

1. `validate_runtime_config()` 在 `yydsmail` 下：
   - 缺少 API URL 时失败
   - 缺少 API Key 时失败
   - 配置齐全时通过
2. `prompt_domain_choice()`：
   - 单域名时自动选中
   - 多域名时可选具体域名
   - 多域名时可选随机域名项

## 8.3 `mail_provider.py` 测试

建议新增测试文件，例如 `tests/test_mail_provider_yydsmail.py`，使用 mock 覆盖：

1. `GET /domains` 响应解析正确
2. 域名列表为空时抛错
3. 固定域名模式下，创建邮箱请求体正确
4. 随机域名模式下，多次 `create_email()` 会重复抽样
5. 创建邮箱成功后，缓存写入正确
6. 拉消息时：
   - 优先使用 temp token
   - 没有 temp token 时回退 API Key
   - 列表成功、详情成功时可被提取器消费
7. 上下文丢失时抛出清晰错误

## 9. 风险与应对

### 风险 1：创建邮箱响应字段与预期不完全一致

应对：

- 代码对响应字段做兼容读取；
- 单元测试优先覆盖最小必需字段；
- 若 token 字段缺失，允许回退到 API Key 读取消息。

### 风险 2：域名接口返回可见但不可实际创建的域名

应对：

- 创建失败时保留远端错误；
- 不在本次实现里做复杂的域名健康度筛选；
- 交由接口返回结果决定是否可用。

### 风险 3：随机域名模式在并发下重复命中同一域名

应对：

- 允许重复；本需求只要求“每次重新随机”，不要求均匀分布或去重。

### 风险 4：消息列表返回摘要，必须额外取详情才能提取验证码/验证链接

应对：

- 明确把“列表 + 详情”作为标准实现路径；
- 不假设列表对象一定包含完整正文。

## 10. 验收标准

满足以下条件即可视为本次设计落地成功：

1. `.env` 中设置 `EMAIL_PROVIDER=yydsmail` 后，程序可以通过运行时配置校验。
2. 启动时能成功拉取 YYDS Mail 域名列表。
3. 启动时能选择具体域名，或选择“随机域名（每创建一个邮箱都重新随机）”。
4. `create_email()` 能成功创建 YYDS Mail 邮箱并返回 `(email, password)`。
5. 轮询逻辑能读取 YYDS Mail 邮件列表/详情，并复用现有提取器拿到链接或验证码。
6. 不影响现有 `cloudflare` / `duckmail` 逻辑。

## 11. 实施前结论

本次最合适的实现方式是：**在现有统一邮箱抽象层中，增量接入独立 `yydsmail` provider**。

这样可以：

- 保持当前 CLI 和服务注册流程不变；
- 将新增逻辑集中在 `config.py`、`mail_provider.py`、`run.py` 和测试中；
- 以最小改动实现官方 API Key 模式、动态域名选择以及每次创建重新随机域名的需求。
