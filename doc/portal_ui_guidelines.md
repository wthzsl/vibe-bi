# 门户 UI 设计规范（apps/portal）

> 适用范围：**平台门户自身**（React + AntD 5）的新增/改动页面与组件。
> 不约束：AI 生成的报表 HTML 的视觉——那部分平台不管布局/配色/主题，见 `skill/SKILL.md`「平台不渲染、不套模板」。本规范只保证**门户这套壳**一致、可维护、不越加越乱。

## 0. 三条硬红线（会被 lint / 评审拦下）

1. **禁止内联十六进制颜色**：不得出现 `"#fff"`、`#0a6cf5` 之类字面量。取色只走设计 token——CSS 变量 `var(--vb-*)`（见 `src/theme/tokens.ts`）或 antd 主题 token。
   - 已由 `eslint.config.js` 的 `no-restricted-syntax` 强制（构建前 `eslint .` 报错）。
2. **禁止裸写布局数字**：`padding: 24`、`maxWidth: 1080`、`margin: 64` 这类魔法数字必须来自 `src/theme/layout.ts` 的 `SPACE` / `LAYOUT`。
3. **页面必须套 `PageShell`**：所有页面用 `<PageShell>` 起头，不再各写各的居中容器 + 标题。异步数据页必须用 `<PageState>` 统一 loading / error / empty 三态。

## 1. 间距栅格

统一 4 的倍数，从 `layout.ts` 取值：

| token | 值 | 典型用途 |
|---|---|---|
| `SPACE.xs` | 4 | 图标与文字间距、Tag 间隙 |
| `SPACE.sm` | 8 | 行内按钮间隙、紧凑块间距 |
| `SPACE.md` | 12 | 表单/卡片内小间隙 |
| `SPACE.lg` | 16 | 卡片间隙、区块内间距 |
| `SPACE.xl` | 24 | 页面留白、标题到内容 |
| `SPACE.xxl` | 32 | 大区块分隔 |

页面级：内容最大宽 `LAYOUT.contentMaxWidth`（1080，居中），顶栏高 `LAYOUT.headerHeight`（56），登录/授权居中卡宽 `LAYOUT.authCardWidth`（360）。

## 2. 页面骨架

```tsx
<PageShell title="报表目录" subtitle="仅展示你有权访问的报表" actions={<Button type="primary">新建</Button>}>
  <PageState loading={loading} error={error} empty={items.length === 0} emptyText="暂无可见报表">
    {/* 正常内容 */}
  </PageState>
</PageShell>
```

- 标题固定 `Typography.Title level={4}`（保持 heading 语义，也是测试钩子）。
- 满幅页（报表 iframe 托管）用 `<PageShell fullBleed>`，去掉居中等宽容器。
- 顶部右侧动作放 `actions`，不要塞进内容区自拼 `Space`。

## 3. 状态与反馈

- **loading**：列表/卡片页用 `Skeleton`（`PageState skeleton`），整页占位用居中 `Spin`。不要白屏等数据。
- **error**：`PageState` 内 `Alert type="error" showIcon`；文案说「发生了什么 + 下一步怎么办」，不堆技术细节。
- **empty**：`Empty` 配一句引导语（如「还没有令牌，点右上角生成一个」）。
- **操作成功/失败**：统一 `App.useApp()` 的 `message`，不引全局 `notification` 散用。

## 4. 表格 / 表单 / 弹窗约定

- 表格统一 `size="small"`、受控 `loading`、给 `rowKey`；空态交给 `Empty`（`Table` 的 `locale.emptyText`）。
- 表单 `layout="vertical"`，每个控件都要有 `label` 或 `aria-label`（可访问性）。
- 破坏性操作（删除/撤销/发布）必须二次确认：行内用 `Popconfirm`，复杂表单用 `Modal` + `okText/cancelText` 写清动作动词。
- 弹窗只放一个 `<Form>`，`onOk` 里 `form.submit()`，提交态用 `confirmLoading`。

## 5. 标签语义（配色只在代码里定义一次）

- 角色：`<RoleTag>`（admin=red / developer=blue / viewer=default）。
- 状态：`<StatusTag tone=…>`（success/warning/info/danger/neutral），语义→色映射只在 `StatusTag.tsx` 定义。
- 新增状态标签**不要**在页面里现写 `color="green"`，先映射到 tone。

## 6. 可访问性

- 每个交互控件有可读名称：`Button` 有文字或 `aria-label`；`Input/Select` 有 `label` 或 `aria-label`。
- 图标按钮必须有 `aria-label`。
- 不用 `href="#"` 充当按钮；用 `Button`/`Typography.Link`。
- 已被 eslint `jsx-a11y/alt-text`、`jsx-a11y/anchor-is-valid` 提醒。

## 7. 主题与明暗

- 亮/暗两套色板只在 `theme/tokens.ts` 定义，`theme/antdTheme.ts` 是唯一「把 token 映射到 antd」的地方。
- 需要非 antd 组件取色时用 `var(--vb-*)` CSS 变量（`applyCssVars` 已注入 `:root`）。
- 禁止在页面里硬编码具体颜色值来「打补丁」。视觉不对就回到 token 层改。

## 8. Do / Don't

| 主题 | Do | Don't |
|---|---|---|
| 布局 | `<PageShell>` + `LAYOUT`/`SPACE` | 每页 `style={{ maxWidth:1080, padding:24 }}` |
| 取色 | `var(--vb-*)` / token / antd 语义色 | `"#1677ff"` 字面量 |
| 状态 | `<PageState>` 三态齐全 | 只渲染成功态，失败白屏 |
| 反馈 | `App.useApp()` 的 message | `alert()` / 裸 console |
| 破坏性操作 | Popconfirm/Modal 二次确认 | 单击即删 |

## 9. 落地即门禁

- 构建前置 `eslint .`（`apps/portal` 的 `build` 脚本），十六进制色、`no-undef`、hooks 规则、未用变量等以 error 拦截。
- 新增页面若绕过 `PageShell`/`PageState`/`layout` token，评审按违反红线处理。
