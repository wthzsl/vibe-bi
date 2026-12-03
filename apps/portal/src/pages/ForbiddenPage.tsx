/**
 * 无权限页：403（报表可见范围不包含当前用户）。
 */
import { Button, Result } from "antd";
import { useNavigate } from "react-router-dom";

export function ForbiddenPage() {
  const navigate = useNavigate();
  return (
    <Result
      status="403"
      title="403"
      subTitle="你没有该报表的查看权限，如需开通请联系报表管理员。"
      extra={
        <Button type="primary" onClick={() => navigate("/")}>
          返回报表目录
        </Button>
      }
    />
  );
}
