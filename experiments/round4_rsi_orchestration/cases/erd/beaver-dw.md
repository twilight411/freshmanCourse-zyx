# dw · 高校数据仓库 E-R 关系图

图中仅包含已选案例引用的实体。连线取自已执行的 SQL 等值连接，表示这些查询实际采用的关系。图中省略基数和未用到的表。

```mermaid
flowchart LR
  n1["academic_terms"]
  n2["course_catalog_subject_offered"]
  n3["fac_building"]
  n4["fac_floor"]
  n5["fac_rooms"]
  n6["fclt_building"]
  n7["fclt_rooms"]
  n8["iap_subject_category"]
  n9["iap_subject_detail"]
  n10["iap_subject_session"]
  n11["iap_subject_sponsor"]
  n12["library_course_instructor"]
  n13["library_reserve_catalog"]
  n14["library_reserve_matrl_detail"]
  n15["library_subject_offered"]
  n16["sis_course_description"]
  n17["sis_department"]
  n18["sis_subject_code"]
  n19["subject_summary"]
  n2 ---|"department_code = department_code"| n17
  n2 ---|"subject_code = course"| n16
  n3 ---|"fac_building_key = building_key"| n5
  n4 ---|"floor_key = floor_key"| n5
  n8 ---|"iap_subject_category_key = iap_subject_category_key"| n9
  n9 ---|"iap_subject_session_key = iap_subject_session_key"| n10
  n9 ---|"iap_subject_sponsor_key = iap_subject_sponsor_key"| n11
  n12 ---|"library_course_instructor_key = library_course_instructor_key"| n14
  n13 ---|"library_reserve_catalog_key = library_reserve_catalog_key"| n14
  n14 ---|"library_subject_offered_key = library_subject_offered_key"| n15
  n16 ---|"course = course_number"| n18
```

## 对应案例

- [dw_real_2](../beaver/case1/reason.md)
- [dw_real_24](../beaver/case2/reason.md)
- [dw_real_116](../beaver/case3/reason.md)
- [dw_19](../beaver/case4/reason.md)
- [dw_5181](../beaver/case5/reason.md)
