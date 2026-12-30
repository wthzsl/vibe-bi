import { Button, Tooltip } from "antd";

/** 按钮旁的 ⓘ 说明：把原本占一整行的规则文案收进悬停提示 */
export function InfoHint({ text, ariaLabel }: { text: string; ariaLabel: string }) {
  return (
    <Tooltip title={text}>
      <Button type="text" size="small" className="vb-icon-btn" aria-label={ariaLabel}>
        <svg
          width="14"
          height="14"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.8"
          strokeLinecap="round"
          strokeLinejoin="round"
          aria-hidden="true"
        >
          <circle cx="12" cy="12" r="9" />
          <path d="M12 11v5" />
          <path d="M12 8h.01" />
        </svg>
      </Button>
    </Tooltip>
  );
}
