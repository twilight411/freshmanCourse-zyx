# neutron · OpenStack 网络 E-R 关系图

图中仅包含已选案例引用的实体。连线取自已执行的 SQL 等值连接，表示这些查询实际采用的关系。图中省略基数和未用到的表。

```mermaid
flowchart LR
  n1["ipallocationpools"]
  n2["lbaas_loadbalancer_statistics"]
  n3["lbaas_loadbalancers"]
  n4["networks"]
  n5["providerresourceassociations"]
  n6["standardattributes"]
  n7["subnetroutes"]
  n8["subnets"]
  n1 ---|"subnet_id = id"| n8
  n2 ---|"loadbalancer_id = id"| n3
  n3 ---|"id = resource_id"| n5
  n4 ---|"standard_attr_id = id"| n6
  n7 ---|"subnet_id = id"| n8
```

## 对应案例

- [neutron_258](../beaver/case6/reason.md)
- [neutron_480](../beaver/case7/reason.md)
- [neutron_550](../beaver/case8/reason.md)
