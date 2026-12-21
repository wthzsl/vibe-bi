/**
 * 数据资产：先选标签，分页查看表；打标签统一走弹窗，标签自由维护。
 */
import {
  App,
  Button,
  Checkbox,
  Flex,
  Input,
  Modal,
  Select,
  Space,
  Spin,
  Table,
  Tag,
  Typography,
} from "antd";
import { useCallback, useEffect, useMemo, useState } from "react";

import { api, type DataAssetItem, type DataConnectionItem } from "../api";
import { EmptyHint } from "../components/EmptyState";
import { StatusTag } from "../components/StatusTag";
import { SPACE } from "../theme/layout";

const PAGE_SIZE = 20;
const MODAL_PAGE_SIZE = 8;

const assetKey = (asset: DataAssetItem) => `${asset.database}.${asset.table}`;
const compareText = (a: string, b: string) => a.localeCompare(b, "zh-Hans-CN");

export function DataAssetsPanel() {
  const { message } = App.useApp();
  const [items, setItems] = useState<DataAssetItem[]>([]);
  const [connections, setConnections] = useState<DataConnectionItem[]>([]);
  const [connection, setConnection] = useState<string | undefined>(undefined);
  const [loading, setLoading] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [includeInactive, setIncludeInactive] = useState(false);
  const [selectedTags, setSelectedTags] = useState<string[]>([]);
  const [page, setPage] = useState(1);

  const [tagOpen, setTagOpen] = useState(false);
  const [tagKeyword, setTagKeyword] = useState("");
  const [tagPage, setTagPage] = useState(1);
  const [tagSelectedKeys, setTagSelectedKeys] = useState<string[]>([]);
  const [tagValues, setTagValues] = useState<string[]>([]);
  const [tagSaving, setTagSaving] = useState(false);

  useEffect(() => {
    void (async () => {
      try {
        const data = await api.adminConnections();
        setConnections(data.items);
        const preferred = data.items.find((item) => item.is_default) ?? data.items[0];
        if (preferred) setConnection(preferred.name);
      } catch (err) {
        message.error(err instanceof Error ? err.message : String(err));
      }
    })();
  }, [message]);

  const load = useCallback(
    async (withInactive: boolean, conn: string) => {
      setLoading(true);
      try {
        const data = await api.adminDataAssets({
          include_inactive: withInactive || undefined,
          connection: conn,
        });
        setItems(data.items);
      } catch (err) {
        message.error(err instanceof Error ? err.message : String(err));
      } finally {
        setLoading(false);
      }
    },
    [message],
  );

  useEffect(() => {
    setSelectedTags([]);
    setPage(1);
    if (connection) void load(includeInactive, connection);
  }, [connection, includeInactive, load]);

  const tagOptions = useMemo(() => {
    const tags = new Set<string>();
    for (const item of items) {
      for (const tag of item.tags) tags.add(tag);
    }
    return [...tags].sort(compareText);
  }, [items]);

  useEffect(() => {
    setSelectedTags((previous) => {
      const next = previous.filter((tag) => tagOptions.includes(tag));
      return next.length === previous.length ? previous : next;
    });
  }, [tagOptions]);

  const filteredAssets = useMemo(() => {
    if (selectedTags.length === 0) return [];
    const selected = new Set(selectedTags);
    return items.filter((item) => item.tags.some((tag) => selected.has(tag)));
  }, [items, selectedTags]);

  const tagResults = useMemo(() => {
    const keyword = tagKeyword.trim().toLowerCase();
    const matched = keyword
      ? items.filter((item) =>
          [item.database, item.table, item.comment].some((text) =>
            text.toLowerCase().includes(keyword),
          ),
        )
      : items;
    return [...matched].sort(
      (a, b) => compareText(a.database, b.database) || compareText(a.table, b.table),
    );
  }, [items, tagKeyword]);

  useEffect(() => {
    setTagPage(1);
  }, [tagKeyword]);

  const toggleTag = (tag: string, checked: boolean) => {
    setSelectedTags((previous) =>
      checked ? [...previous, tag] : previous.filter((item) => item !== tag),
    );
    setPage(1);
  };

  const sync = async () => {
    if (!connection) return;
    setSyncing(true);
    try {
      const result = await api.adminSyncDataAssets(connection);
      message.success(
        `同步完成：共 ${result.total} 张表，新增 ${result.added}，更新 ${result.updated}，失效 ${result.inactive}`,
      );
      await load(includeInactive, connection);
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    } finally {
      setSyncing(false);
    }
  };

  const openTagModal = () => {
    setTagKeyword("");
    setTagPage(1);
    setTagSelectedKeys([]);
    setTagValues([]);
    setTagOpen(true);
  };

  const changeTagSelection = (keys: string[]) => {
    setTagSelectedKeys(keys);
    if (keys.length === 1) {
      const target = items.find((item) => assetKey(item) === keys[0]);
      if (target) setTagValues(target.tags);
    }
  };

  const saveTags = async () => {
    if (tagSelectedKeys.length === 0) {
      message.warning("请先勾选要打标签的表");
      return;
    }
    const tags = tagValues.map((tag) => tag.trim()).filter(Boolean);
    if (tags.length === 0) {
      message.warning("请至少输入一个标签");
      return;
    }
    const selected = new Set(tagSelectedKeys);
    const targets = items.filter((item) => selected.has(assetKey(item)));
    if (!connection) return;
    setTagSaving(true);
    try {
      const result = await api.adminUpdateAssetTags(
        targets.map((item) => ({ database: item.database, table: item.table, connection })),
        [...new Set(tags)],
      );
      message.success(`已更新 ${result.updated} 张表的标签`);
      setTagOpen(false);
      await load(includeInactive, connection);
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    } finally {
      setTagSaving(false);
    }
  };

  return (
    <Space direction="vertical" size={SPACE.md} style={{ width: "100%" }}>
      <Flex justify="space-between" align="flex-start" wrap gap={SPACE.lg}>
        {tagOptions.length > 0 ? (
          <div className="vb-asset-filter-row" style={{ flex: 1, minWidth: 0 }}>
            <div className="vb-asset-filter-options">
              {tagOptions.map((option) => (
                <Tag.CheckableTag
                  key={option}
                  checked={selectedTags.includes(option)}
                  onChange={(checked) => toggleTag(option, checked)}
                >
                  {option}
                </Tag.CheckableTag>
              ))}
            </div>
          </div>
        ) : null}
        <Space wrap size={SPACE.sm}>
          {connections.length > 0 ? (
            <Select
              aria-label="数据连接"
              style={{ width: 140 }}
              value={connection}
              onChange={setConnection}
              options={connections.map((item) => ({
                value: item.name,
                label: item.is_default ? `${item.name}（默认）` : item.name,
              }))}
            />
          ) : null}
          <Checkbox
            checked={includeInactive}
            onChange={(event) => setIncludeInactive(event.target.checked)}
          >
            含已失效
          </Checkbox>
          <Button loading={syncing} onClick={() => void sync()}>
            同步表清单
          </Button>
          <Button type="primary" onClick={openTagModal}>
            打标签
          </Button>
        </Space>
      </Flex>

      {selectedTags.length === 0 ? (
        <div className="vb-asset-empty-panel">
          <Spin spinning={loading}>
            <EmptyHint>先选择标签，再查看对应的数据表</EmptyHint>
          </Spin>
        </div>
      ) : (
        <Table<DataAssetItem>
          className="vb-asset-table"
          rowKey={assetKey}
          size="small"
          loading={loading}
          dataSource={filteredAssets}
          pagination={{
            current: page,
            pageSize: PAGE_SIZE,
            showSizeChanger: false,
            showTotal: (total) => `共 ${total} 张表`,
          }}
          onChange={(pager, _filters, _sorter, extra) => {
            setPage(extra.action === "sort" ? 1 : (pager.current ?? 1));
          }}
          locale={{ emptyText: <EmptyHint>没有匹配的数据表</EmptyHint> }}
          columns={[
            {
              title: "表名",
              key: "table",
              sorter: (a, b) =>
                compareText(a.table, b.table) || compareText(a.database, b.database),
              defaultSortOrder: "ascend",
              render: (_, item) => (
                <span title={`${item.database}.${item.table}`}>
                  <span className="vb-asset-table-db">{item.database}.</span>
                  <span className="vb-asset-table-name">{item.table}</span>
                </span>
              ),
            },
            {
              title: "是否有标签",
              key: "has_tags",
              width: 104,
              sorter: (a, b) => Number(b.tags.length > 0) - Number(a.tags.length > 0),
              render: (_, item) =>
                item.tags.length > 0 ? (
                  <span className="vb-asset-ok">有</span>
                ) : (
                  <span className="vb-asset-placeholder">无</span>
                ),
            },
            {
              title: "是否失效",
              key: "active",
              width: 88,
              sorter: (a, b) => Number(b.active) - Number(a.active),
              render: (_, item) =>
                item.active ? (
                  <span className="vb-asset-ok">
                    <span className="vb-asset-dot vb-asset-dot-ok" aria-hidden="true" />
                    正常
                  </span>
                ) : (
                  <StatusTag tone="neutral">已失效</StatusTag>
                ),
            },
          ]}
        />
      )}

      <Modal
        open={tagOpen}
        title="打标签"
        width={720}
        onCancel={() => setTagOpen(false)}
        footer={[
          <Button key="cancel" disabled={tagSaving} onClick={() => setTagOpen(false)}>
            取消
          </Button>,
          <Button key="ok" type="primary" loading={tagSaving} onClick={() => void saveTags()}>
            保存
          </Button>,
        ]}
      >
        <Space direction="vertical" size={SPACE.md} style={{ width: "100%" }}>
          <Input.Search
            allowClear
            aria-label="搜索要打标签的表"
            placeholder="搜索库名、表名、注释"
            value={tagKeyword}
            onChange={(event) => setTagKeyword(event.target.value)}
          />
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            已选 {tagSelectedKeys.length} 张表；搜索并勾选表后，在下方设置标签。
          </Typography.Text>
          <Table<DataAssetItem>
            className="vb-asset-table"
            rowKey={assetKey}
            size="small"
            dataSource={tagResults}
            pagination={{
              current: tagPage,
              pageSize: MODAL_PAGE_SIZE,
              showSizeChanger: false,
              onChange: setTagPage,
            }}
            locale={{
              emptyText: (
                <EmptyHint>
                  {items.length === 0
                    ? "还没有表清单，点击右上角「同步表清单」"
                    : tagKeyword.trim()
                      ? "没有匹配的数据表"
                      : "没有可打标签的表"}
                </EmptyHint>
              ),
            }}
            rowSelection={{
              selectedRowKeys: tagSelectedKeys,
              preserveSelectedRowKeys: true,
              onChange: (keys) => changeTagSelection(keys.map(String)),
            }}
            columns={[
              {
                title: "表名",
                key: "table",
                render: (_, item) => `${item.database}.${item.table}`,
              },
              {
                title: "当前标签",
                key: "tags",
                render: (_, item) =>
                  item.tags.length > 0 ? (
                    <Space size={SPACE.xs} wrap>
                      {item.tags.map((tag) => (
                        <Tag key={tag}>{tag}</Tag>
                      ))}
                    </Space>
                  ) : (
                    <span className="vb-asset-placeholder">未打标签</span>
                  ),
              },
              {
                title: "状态",
                key: "active",
                width: 78,
                render: (_, item) =>
                  item.active ? "正常" : <StatusTag tone="neutral">已失效</StatusTag>,
              },
            ]}
          />
          <div>
            <Typography.Text style={{ fontSize: 12 }}>标签（可多选或回车新增）</Typography.Text>
            <Select
              mode="tags"
              style={{ width: "100%", marginTop: SPACE.xs }}
              aria-label="标签"
              placeholder="选择或输入标签"
              value={tagValues}
              onChange={setTagValues}
              options={tagOptions.map((tag) => ({ value: tag, label: tag }))}
            />
          </div>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            保存后会统一覆盖所选表的标签。
          </Typography.Text>
        </Space>
      </Modal>
    </Space>
  );
}
