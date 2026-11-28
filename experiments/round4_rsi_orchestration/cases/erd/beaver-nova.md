# nova · OpenStack 计算 E-R 关系图

图中仅包含已选案例引用的实体。连线取自已执行的 SQL 等值连接，表示这些查询实际采用的关系。图中省略基数和未用到的表。

```mermaid
flowchart LR
  n1["instance_extra"]
  n2["instance_system_metadata"]
  n3["instances"]
  n1 ---|"instance_uuid = uuid"| n3
  n2 ---|"instance_uuid = uuid"| n3
```

## 对应案例

- [nova_395](../beaver/case9/reason.md)
- [nova_240](../beaver/case10/reason.md)
