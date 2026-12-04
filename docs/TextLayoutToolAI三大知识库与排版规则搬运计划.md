# TextLayoutToolAI 三大知识库与排版规则搬运计划

## 0. 本次先处理的问题

截图里的重复配置已按下面规则处理：

- 自动处理区保留：截取字数、抓取并发、抓取重试、默认 AI 文案数量、最大 AI 文案数量、默认处理行数、锚点行数、改文温度、改文提示词、自动开关。
- AI 接口配置区只保留：API 地址、API Key、模型名、超时、并发、重试、max_tokens、temperature、top_p、presence、frequency、流式、JSON 模式、思考开关、额外 JSON、测试接口。
- `默认处理行数` 不再放在 AI 接口配置里，避免和自动处理区重复影响。
- 增加独立保存入口：`保存自动处理配置`、`保存 AI 配置`、`保存配置`。预设保存和删除也会立即保存到本地。

## 1. 资料来源清单

只把业务资料、规则和提示词结构搬到新系统，不自动搬 API Key、网站账号、密码、登录配置。

### TextLayoutToolAI 数据文件

- `F:\批量改文工具系统\TextLayoutToolAI\_internal\data\config.json`
  - `opening_phrase_templates`：174 条开头词模板。
  - `category_options`：18 个分类。
  - `ai_prompt_profiles`：8 套正式 AI 改文提示词档案。
  - `temp_instruction_templates`：6 条临时改文指令模板。
  - `ai_prompt_templates`：1 套模板。
  - `mimicry_settings`：高仿默认设置。
  - `mimicry_prompts`：1 套高仿提示词。
  - `chapter_exact_rules`：9 条章节整行规则。
  - `chapter_inline_rules`：9 条章节开头整行规则。
  - `chapter_builtin_exact_rules`：8 条内置章节整行规则。
  - `chapter_builtin_inline_rules`：7 条内置章节开头整行规则。
- `F:\批量改文工具系统\TextLayoutToolAI\_internal\data\rules.json`
  - `sensitive`：446 条敏感词/替换规则。
  - `symbol_rules`：17 条字位符号触发规则。
  - `pair_fill_rules`：10 条成对补符号规则。

### TextLayoutToolAI 说明和逻辑文件

- `F:\批量改文工具系统\TextLayoutToolAI\FIX_NOTE_MASTER_REWRITE_PROMPT_20260608.txt`
  - 改文大师主提示词、用户提示词模板、changed_lines JSON 返回格式、开头词执行规则。
- `F:\批量改文工具系统\TextLayoutToolAI\AI#U6539#U6587#U6307#U4ee4_#U9700#U8981#U66ff#U6362#U90e8#U5206_#U5f00#U5934#U8bcd#U5e93#U4f18#U5316.txt`
  - 开头词库和爆款话题的使用规则：只借开口方式、句式节奏、钩子方向，不改原文主线。
- `F:\批量改文工具系统\TextLayoutToolAI\#U9ad8#U4eff#U6587#U7ae0#U4fee#U590d#U589e#U5f3a#U8bf4#U660e.txt`
  - 高仿文章逻辑：AI 只仿写前段，后段锚点由本地原样拼回。
- `F:\批量改文工具系统\TextLayoutToolAI\章节序号清洗与丢弃空行规格.md`
  - 章节清洗、动态章节规则、丢弃空行、段落样式的完整规格。
- `F:\批量改文工具系统\TextLayoutToolAI\FIX_NOTE_PAIR_FILL_STRICT_20260608.txt`
  - 成对补符号严格规则。
- `F:\批量改文工具系统\TextLayoutToolAI\FIX_NOTE_SYMBOL_TRIGGER_UI_20260609.txt`
  - 字位符号触发位置和 AI 返回后不乱换行规则。
- `F:\批量改文工具系统\TextLayoutToolAI\patch_runtime.py`
  - 排版、章节清洗、AI 合并、敏感词和符号规则的主要运行逻辑参考。
- `F:\批量改文工具系统\TextLayoutToolAI\extension_tabs_runtime.py`
  - 高仿文章、开头词库、爆款开头拆解、提示词生成、任务队列增强参考。
- `F:\批量改文工具系统\TextLayoutToolAI\layout_preview_runtime.py`
  - 批量排版预览、行宽、行数、标点不顶行参考。

## 2. 新系统文件设计

继续保持“文件名只用 ID”的原则，知识库和配置放在 `config` 下，任务内容放在 `data` 下。

```text
批量原文改文系统/
  config/
    app.json
    platforms.json
    styles.json
    sensitive.json
    knowledge/
      high_imitation.json
      opening_phrases.json
      rewrite_templates.json
      rewrite_plans.json
      layout_rules.json
      symbol_rules.json
      chapter_rules.json
  data/
    meta/{id}.json
    original_raw/{id}.txt
    original/{id}.txt
    ai/ai1/{id}.txt
    ai/ai2/{id}.txt
    ai/ai3/{id}.txt
    logs/{id}.jsonl
```

说明：

- `original_raw/{id}.txt` 保存接口返回的纯原文，不被排版、敏感词、章节清洗覆盖。
- `original/{id}.txt` 保存处理后的原文，用于显示、AI 改文和后续提交。
- `ai/aiN/{id}.txt` 保存每个 AI 文案版本。
- `meta/{id}.json` 记录该任务选择的平台、风格类型、男女频、使用的知识库、使用的提示词模板、开头词、AI 版本数、处理状态和错误。

## 3. 三大知识库设计

### 3.1 高仿文章知识库

目标：通过参考文案的一比一高仿技巧来处理原文，但不照搬参考剧情。

文件：`config/knowledge/high_imitation.json`

每条资料建议结构：

```json
{
  "id": "mimic_001",
  "name": "高仿参考文案名称",
  "gender": "女频",
  "style": "现代世情",
  "tags": ["复仇", "打脸"],
  "reference_text": "参考文案",
  "analysis": "可选：AI或人工拆出的开口方式、节奏、冲突结构",
  "enabled": true
}
```

处理逻辑：

1. 根据任务的 `风格类型 + 男女频 + 原文前段` 找候选高仿参考。
2. 如果配置为自动匹配，先用本地标签筛选，再调用 rewrite 模型判断最适合的参考。
3. AI 只处理原文前 `process_line_count` 行。
4. `anchor_line_count` 行只作为只读锚点发送给 AI，不让 AI 改。
5. 本地删除原文前 N 行，插入 AI 高仿前段，再把原文后段原样拼回。
6. 如果 AI 返回整篇或重复后段，本地做重复后段裁剪。

### 3.2 爆款开头词库

目标：把 TextLayoutToolAI 的 174 条开头词模板搬进新系统，用于改文指令调用。

文件：`config/knowledge/opening_phrases.json`

每条资料建议结构：

```json
{
  "id": "opening_001",
  "category": "现代虐文",
  "name": "开头词名称",
  "content": "开头词模板",
  "enabled": true,
  "linked_template_ids": ["rewrite_master"]
}
```

处理逻辑：

1. 每个任务可以自动选开头词，也可以手动指定开头词。
2. 自动选择时按 `分类/风格类型/男女频/原文冲突` 匹配。
3. 开头词只作为开口方式、句式节奏、钩子方向，不作为剧情来源。
4. 最终输出不允许保留 `剧情锚点`、`回钩过渡` 等槽位文字。
5. 批量处理时每个 ID 读取自己的开头词快照，不能串用当前界面的开头词。

### 3.3 批量改文指令知识库

目标：搬运 TextLayoutToolAI 的 AI 指令模板和提示词逻辑，用 AI 配置里的 rewrite 模型执行改文。

文件：`config/knowledge/rewrite_templates.json`

每条资料建议结构：

```json
{
  "id": "rewrite_master",
  "name": "改文大师",
  "system_prompt": "系统提示词",
  "user_prompt_template": "用户提示词模板",
  "required_variables": [
    "content_id",
    "full_text",
    "target_lines_text",
    "anchor_lines_text",
    "line_count",
    "extra_instruction"
  ],
  "response_mode": "changed_lines_json",
  "enabled": true
}
```

处理逻辑：

1. 从处理后的原文取前 `process_line_count` 行作为待处理块。
2. 再取后面 `anchor_line_count` 行作为只读锚点。
3. 组合 `改文模板 + 开头词 + 高仿参考 + 临时指令`。
4. 调用 `ai_assignments.rewrite` 对应模型。
5. 允许生成多个 AI 文案，数量来自 `rewrite.default_ai_count`，上限来自 `rewrite.max_ai_count`。
6. 每个 AI 文案单独保存为 `data/ai/aiN/{id}.txt`。
7. 原文永远保留，不被 AI 输出覆盖。

## 4. 批量排版、敏感词、符号和章节清洗

### 4.1 排版处理顺序

对原文和 AI 文案都走同一套处理器，是否启用由配置控制。

```text
统一换行
应用普通替换规则
应用敏感词规则
章节序号清洗
重复标点归一
字位符号触发换行或普通智能换行
成对补符号
清理纯符号行和符号残片
再次章节序号清洗
段落样式
丢弃空行
保存到本地 ID 文件
```

### 4.2 敏感词库

文件：`config/sensitive.json`

需要从 `rules.json.sensitive` 搬运 446 条，并扩展为可配置入口：

```json
{
  "groups": [
    {
      "name": "默认敏感词",
      "enabled": true,
      "apply_to_original": true,
      "apply_to_ai": true,
      "rules": [
        {"find": "敏感词", "replace": "替换词", "enabled": true}
      ]
    }
  ]
}
```

页面入口支持：

- 单条添加：`敏感词 => 替换词`
- 批量添加：一行一条，支持 `敏感词=>替换词`、`敏感词,替换词`、`敏感词\t替换词`
- 选择应用范围：原文、AI 文案、两者都处理
- 启用/停用、搜索、删除、导入、导出

### 4.3 字位符号规则

文件：`config/knowledge/symbol_rules.json`

需要搬运：

- `symbol_rules`：17 条触发符号规则。
- `pair_fill_rules`：10 条成对补符号规则。
- `symbol_trim_positions`
- `symbol_trim_allow_adjacent`
- `enable_symbol_trim`

核心规则：

- 开启字位符号后，只在配置的字符位置命中触发符号时换行。
- 允许前后 1 位时，才检查相邻位置。
- AI 返回结果不再被普通 32 字规则乱切。
- 成对补符号只补已经出现过的一侧，不给纯文字行凭空加符号。

### 4.4 章节序号清洗

文件：`config/knowledge/chapter_rules.json`

需要搬运：

- `chapter_cleanup_enabled`
- `chapter_remove_standalone`
- `chapter_remove_inline`
- `chapter_max_n`
- `chapter_exact_rules`
- `chapter_inline_rules`
- `chapter_builtin_exact_rules`
- `chapter_builtin_inline_rules`

页面入口支持：

- 开关：章节清洗、删除独立章节行、删除章节开头整行、丢弃空行。
- 傻瓜式添加规则：输入样例，自动生成动态同类规则。
- 高级添加：直接输入正则规则。
- 测试框：输入几行样例，预览清洗结果。

## 5. 全自动处理链路

点击首页 `开始处理` 后完整链路：

1. 解析书籍信息，生成或补齐 `meta/{id}.json`。
2. 缺少风格类型或男女频时，调用 `classifier` 模型判断。
3. 按选定平台 ID 抓原文，不做平台保底。
4. 保存纯原文到 `original_raw/{id}.txt`。
5. 对原文执行章节清洗、敏感词、排版和符号规则。
6. 保存处理后原文到 `original/{id}.txt`。
7. 如果配置 `auto_rewrite_after_fetch=true`，进入改文流程。
8. 按任务配置选择改文方案：
   - 高仿文章
   - 开头词 + 改文指令
   - 纯改文指令
9. 按 AI 文案数量生成 `ai1/ai2/ai3...`。
10. 对 AI 文案执行敏感词、章节清洗、排版、符号规则。
11. 更新任务状态、日志、详情页展示内容。

## 6. 配置页面新增入口

配置页后续新增 6 个区域：

1. `自动处理`
   - 抓原文、自动补齐风格/男女频、抓取后自动改文、AI 文案数量、处理行数、锚点行数。
2. `AI 接口`
   - 只处理接口、模型、并发、重试、JSON、流式、温度等。
3. `知识库`
   - 高仿文章、爆款开头词、改文指令三套库分开管理。
4. `改文方案`
   - 配置当前使用高仿、开头词+指令、纯指令，支持默认方案和按风格自动匹配。
5. `排版规则`
   - 批量排版、字位符号、成对补符号、章节清洗、空行规则。
6. `敏感词`
   - 批量添加、导入 TextLayoutToolAI、按原文/AI 范围启用。

## 7. 搬运实施阶段

### 第一阶段：安全导入器

- 新增 `config/knowledge` 目录和默认空库。
- 写 TextLayoutToolAI 导入器，只读取 `config.json` 和 `rules.json` 的指定字段。
- 过滤 API Key、账号、密码、网站提交配置。
- 支持预览导入数量、覆盖导入、合并导入、备份旧库。

### 第二阶段：排版处理器

- 还原章节清洗、敏感词替换、字位符号、成对补符号、段落样式。
- 对原文和 AI 文案都可配置是否处理。
- 保存 raw 原文和处理后原文，避免原文被覆盖。

### 第三阶段：改文模板引擎

- 导入 8 套 AI prompt profile、6 条临时指令、1 套高仿提示词。
- 支持模板变量填充。
- 支持 `changed_lines` JSON 返回和普通正文兜底解析。
- 处理行数和锚点行数只从 rewrite 配置读取。

### 第四阶段：三种改文方案

- 高仿文章方案：参考文匹配 + 前段仿写 + 后段原样拼回。
- 开头词 + 改文指令方案：每个 ID 独立选择开头词，插入改文模板。
- 纯指令改文方案：无开头词时按原文最强冲突开头。

### 第五阶段：全自动批量运行

- 首页开始处理后按配置自动完成：抓原文、处理原文、AI 改文、处理 AI 文案、保存文件。
- 任务页支持查看每个 ID 使用的知识库、模板、开头词、AI 模型、失败原因。
- 支持批量重试，只重跑失败环节，不重复覆盖已成功结果，除非用户勾选强制重跑。

## 8. 测试清单

- 配置保存后重启系统仍保留。
- AI 接口配置中不再出现处理行数。
- 导入 TextLayoutToolAI 时不导入密钥、账号、密码。
- 开头词导入数量为 174 条，分类为 18 个。
- 改文模板导入数量为 8 套正式模板和 6 条临时指令。
- 敏感词导入数量为 446 条。
- 字位符号导入数量为 17 条，成对补符号导入数量为 10 条。
- 章节规则导入数量和原数据一致。
- 抓取成功后保存 raw 原文和处理后原文。
- AI 数量设为 1/2/3 时生成对应 `ai1/ai2/ai3` 文件。
- 高仿方案只替换前 N 行，后段原文原样拼回。
- 开头词方案每个 ID 使用自己的开头词，不串任务。
- 敏感词和排版能分别作用于原文、AI 文案或两者。
- 章节清洗命中后按丢弃空行开关决定是否删除空行。
- 失败任务可以批量重试、选择重试、删除失败任务。

## 9. 注意事项

- 图片只作为界面问题参考，实际执行以用户文字需求和本计划为准。
- 老工具里的网站提交、登录账号、密码、API Key 不自动搬运。
- 高仿文章知识库目前先建立结构和导入入口；用户后续可以继续添加参考文案。
- 原文保留分两份：raw 原文永久保留，处理后原文用于 AI 和提交。
- 后续真正搬运前，先做一次导入预览，让用户看到每类资料数量，再执行合并或覆盖。
