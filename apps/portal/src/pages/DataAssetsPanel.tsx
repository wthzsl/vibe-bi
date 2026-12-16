/**
 * 数据资产：先选业务域，再选标签，分页查看表；打标签统一走弹窗。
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

import { api, type DataAssetItem, type DomainOption } from "../api";
import { EmptyHint } from "../components/EmptyState";
import { StatusTag } from "../components/StatusTag";
import { SPACE } from "../theme/layout";

const UNTAGGED_TAG = "__untagged__";
const PAGE_SIZE = 20;
const MODAL_PAGE_SIZE = 8;

const assetKey = (asset: DataAssetItem) => `${asset.database}.${asset.table}`;
const compareText = (a: string, b: string) => a.localeCompare(b, "zh-Hans-CN");

export function DataAssetsPanel() {
  const { message } = App.useApp();
  const [domains, setDomains] = useState<DomainOption[]>([]);
  const [items, setItems] = useState<DataAssetItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [includeInactive, setIncludeInactive] = useState(false);
  const [domainFilter, setDomainFilter] = useState("all");
  const [selectedTags, setSelectedTags] = useState<string[]>([]);
  const [page, setPage] = useState(1);

  const [tagOpen, setTagOpen] = useState(false);
  const [tagKeyword, setTagKeyword] = useState("");
  const [tagPage, setTagPage] = useState(1);
  const [tagSelectedKeys, setTagSelectedKeys] = useState<string[]>([]);
  const [tagDomain, setTagDomain] = useState<string | undefined>(undefined);
  const [tagExtraTags, setTagExtraTags] = useState<string[]>([]);
  const [tagSaving, setTagSaving] = useState(false);

  const load = useCallback(
    async (withInactive: boolean) => {
      setLoading(true);
      try {
        const data = await api.adminDataAssets({
          include_inactive: withInactive || undefined,
        });
        setItems(data.items);
        setDomains(data.domains);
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
    void load(includeInactive);
  }, [includeInactive, load]);

  const domainCodeSet = useMemo(() => new Set(domains.map((domain) => domain.code)), [domains]);
  const domainOf = useCallback(
    (asset: DataAssetItem): string | undefined => {
      const first = asset.tags[0];
      return first && domainCodeSet.has(first) ? first : undefined;
    },
    [domainCodeSet],
  );

  const scopedAssets = useMemo(
    () =>
      domainFilter === "all" ? items : items.filter((item) => domainOf(item) === domainFilter),
    [items, domainFilter, domainOf],
  );

  const tagOptions = useMemo(() => {
    const tags = new Set<string>();
    let hasUntagged = false;
    for (const item of scopedAssets) {
      if (item.tags.length <= 1) hasUntagged = true;
      for (const tag of item.tags.slice(1)) tags.add(tag);
    }
    const options = [...tags].sort(compareText);
    if (hasUntagged) options.push(UNTAGGED_TAG);
    return options;
  }, [scopedAssets]);

  useEffect(() => {
    setSelectedTags((previous) => {
      const next = previous.filter((tag) => tagOptions.includes(tag));
      return next.length === previous.length ? previous : next;
    });
  }, [tagOptions]);

  const filteredAssets = useMemo(() => {
    if (selectedTags.length === 0) return [];
    const selected = new Set(selectedTags);
    return scopedAssets.filter((item) => {
      const extras = item.tags.slice(1);
      if (extras.some((tag) => selected.has(tag))) return true;
      return selected.has(UNTAGGED_TAG) && extras.length === 0;
    });
  }, [scopedAssets, selectedTags]);

  const allKnownTags = useMemo(() => {
    const tags = new Set<string>();
    for (const item of items) {
      for (const tag of item.tags.slice(1)) tags.add(tag);
    }
    return [...tags].sort(compareText);
  }, [items]);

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

  const changeDomain = (value: string) => {
    setDomainFilter(value);
    setSelectedTags([]);
    setPage(1);
  };

  const toggleTag = (tag: string, checked: boolean) => {
    setSelectedTags((previous) =>
      checked ? [...previous, tag] : previous.filter((item) => item !== tag),
    );
    setPage(1);
  };

  const sync = async () => {
    setSyncing(true);
    try {
      const result = await api.adminSyncDataAssets();
      message.success(
        `同步完成：共 ${result.total} 张表，新增 ${result.added}，更新 ${result.updated}，失效 ${result.inactive}`,
      );
      await load(includeInactive);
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
    setTagDomain(undefined);
    setTagExtraTags([]);
    setTagOpen(true);
  };

  const changeTagSelection = (keys: string[]) => {
    setTagSelectedKeys(keys);
    if (keys.length === 1) {
      const target = items.find((item) => assetKey(item) === keys[0]);
      if (target) {
        setTagDomain(domainOf(target));
        setTagExtraTags(target.tags.slice(1));
      }
    }
  };

  const saveTags = async () => {
    if (tagSelectedKeys.length === 0) {
      message.warning("请先勾选要打标签的表");
      return;
    }
    if (!tagDomain) {
      message.error("请选择业务域");
      return;
    }
    const selected = new Set(tagSelectedKeys);
    const targets = items.filter((item) => selected.has(assetKey(item)));
    const tags = [tagDomain, ...tagExtraTags.map((tag) => tag.trim()).filter(Boolean)].filter(
      (tag, index, all) => all.indexOf(tag) === index,
    );
    setTagSaving(true);
    try {
      const result = await api.adminUpdateAssetTags(
        targets.map((item) => ({ database: item.database, table: item.table })),
        tags,
      );
      message.success(`已更新 ${result.updated} 张表的标签`);
      setTagOpen(false);
      await load(includeInactive);
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    } finally {
      setTagSaving(false);
    }
  };

  const domainOptions = [
    { value: "all", label: "全部" },
    ...domains.map((domain) => ({ value: domain.code, label: domain.name })),
  ];

  return (
    <Space direction="vertical" size={SPACE.md} style={{ width: "100%" }}>
      <Flex justify="space-between" align="flex-start" wrap gap={SPACE.lg}>
        <Space direction="vertical" size={SPACE.sm} style={{ flex: 1, minWidth: 0 }}>
          <div className="vb-asset-filter-row">
            <span className="vb-asset-filter-label">业务域</span>
            <div className="vb-asset-filter-options vb-asset-domain-options">
              {domainOptions.map((option) => (
                <Tag.CheckableTag
                  key={option.value}
                  checked={domainFilter === option.value}
                  onChange={(checked) => {
                    if (checked) changeDomain(option.value);
                  }}
                >
                  {option.label}
                </Tag.CheckableTag>
              ))}
            </div>
          </div>
          <div className="vb-asset-filter-row">
            <span className="vb-asset-filter-label">标签</span>
            <div className="vb-asset-filter-options">
              {tagOptions.length === 0 ? (
                <span className="vb-asset-filter-empty">
                  {domainFilter === "all"
                    ? "还没有标签，点击右上角「打标签」添加"
                    : "该业务域还没有标签"}
                </span>
              ) : (
                tagOptions.map((option) => (
                  <Tag.CheckableTag
                    key={option}
                    checked={selectedTags.includes(option)}
                    onChange={(checked) => toggleTag(option, checked)}
                  >
                    {option === UNTAGGED_TAG ? "未打标签" : option}
                  </Tag.CheckableTag>
                ))
              )}
            </div>
          </div>
        </Space>
        <Space wrap size={SPACE.sm}>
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
              title: "标签",
              key: "tags",
              render: (_, item) =>
                item.tags.length > 1 ? (
                  <div className="vb-asset-tags-cell">
                    {item.tags.slice(1).map((tag) => (
                      <span key={tag} className="vb-asset-chip">
                        {tag}
                      </span>
                    ))}
                  </div>
                ) : (
                  <span className="vb-asset-placeholder">未打标签</span>
                ),
            },
            {
              title: "状态",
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
            已选 {tagSelectedKeys.length} 张表；搜索并勾选表后，再设置业务域和标签。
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
                render: (_, item) => {
                  const tags = item.tags.slice(1);
                  return tags.length > 0 ? (
                    <Space size={SPACE.xs} wrap>
                      {tags.map((tag) => (
                        <Tag key={tag}>{tag}</Tag>
                      ))}
                    </Space>
                  ) : (
                    <span className="vb-asset-placeholder">未打标签</span>
                  );
                },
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
            <Typography.Text style={{ fontSize: 12 }}>业务域</Typography.Text>
            <Select
              style={{ width: "100%", marginTop: SPACE.xs }}
              aria-label="业务域"
              placeholder="选择业务域"
              value={tagDomain}
              onChange={setTagDomain}
              options={domains.map((domain) => ({ value: domain.code, label: domain.name }))}
            />
          </div>
          <div>
            <Typography.Text style={{ fontSize: 12 }}>标签（可多选或回车新增）</Typography.Text>
            <Select
              mode="tags"
              style={{ width: "100%", marginTop: SPACE.xs }}
              aria-label="标签"
              placeholder="选择或输入标签"
              value={tagExtraTags}
              onChange={setTagExtraTags}
              options={allKnownTags.map((tag) => ({ value: tag, label: tag }))}
            />
          </div>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            保存后会统一覆盖所选表的业务域与标签。
          </Typography.Text>
        </Space>
      </Modal>
    </Space>
  );
}
