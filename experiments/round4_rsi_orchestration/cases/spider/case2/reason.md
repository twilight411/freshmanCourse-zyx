# Spider 2.0-Lite · local199

**sqlite-sakila** · **基线错误** · **主因 Schema Linking** · Qwen Flash · 武大非思考

**英文题干**　Can you identify the year and month with the highest rental orders created by the store's staff for each store? Please list the store ID, the year, the month, and the total rentals for those dates.

**中文题干**　请找出每家门店员工经办的租借订单数最多的年份和月份，并列出门店 ID、年份、月份与订单数。

**题目究竟想问什么**　以经办员工所属门店作为租借记录的门店维度。按门店和年月计数，再取每店的最高月份。

**表关系**　`rental.staff_id → staff.staff_id` 连接经办员工，`rental.inventory_id → inventory.inventory_id` 则连接库存。两个目标表都含 `store_id`。

本地审阅记录未标记题意歧义。

## Text-to-SQL 错误归因与真实执行核查

**执行现象**　三路查询各 2 行，但原查询的两个门店计数都不等于参考。

**复核结论**　模型从库存表获取 `store_id`，把库存归属当成订单经办归属。调整使用 `staff.store_id`，同时用 RANK 保留可能的并列峰值。此快照两个门店的峰值月份均为 2005 年 7 月。

### 实库数据验证证据

将 rental 同时关联 staff 和 inventory，2005 年 7 月有 3,286 条记录的两个门店 ID 不同。原计数为门店 1 的 3,334 与门店 2 的 3,375，调整与参考分别为 3,342 与 3,367。

### SQL 子句级变化

JOIN 从 inventory_id 改为 staff_id，SELECT 与 GROUP BY 同步转用 staff.store_id。外层窗口按门店保留月度计数并列最大值。

## Prediction SQL、调整后 SQL、参考 SQL 与真实执行结果

### 模型预测 SQL

```sql
WITH monthly_rentals AS (
    SELECT
        i.store_id,
        STRFTIME('%Y', r.rental_date) AS year,
        STRFTIME('%m', r.rental_date) AS month,
        COUNT(*) AS total_rentals
    FROM rental r
    JOIN inventory i ON r.inventory_id = i.inventory_id
    GROUP BY i.store_id, STRFTIME('%Y', r.rental_date), STRFTIME('%m', r.rental_date)
),
ranked_rentals AS (
    SELECT
        store_id,
        year,
        month,
        total_rentals,
        ROW_NUMBER() OVER (PARTITION BY store_id ORDER BY total_rentals DESC) AS rn
    FROM monthly_rentals
)
SELECT
    store_id,
    year,
    month,
    total_rentals
FROM ranked_rentals
WHERE rn = 1;
```

实际返回 **2 行**，**2 个不同元组**。

```json
[[1, "2005", "07", 3334], [2, "2005", "07", 3375]]
```

### 调整后 SQL

```sql
WITH monthly_rentals AS (
    SELECT
        s.store_id,
        STRFTIME('%Y', r.rental_date) AS year,
        STRFTIME('%m', r.rental_date) AS month,
        COUNT(*) AS total_rentals
    FROM rental r
    JOIN staff s ON r.staff_id = s.staff_id
    GROUP BY s.store_id, STRFTIME('%Y', r.rental_date), STRFTIME('%m', r.rental_date)
),
ranked_rentals AS (
    SELECT
        store_id,
        year,
        month,
        total_rentals,
        RANK() OVER (PARTITION BY store_id ORDER BY total_rentals DESC) AS rn
    FROM monthly_rentals
)
SELECT
    store_id,
    year,
    month,
    total_rentals
FROM ranked_rentals
WHERE rn = 1;
```

实际返回 **2 行**，**2 个不同元组**。

```json
[[1, "2005", "07", 3342], [2, "2005", "07", 3367]]
```

### 存档参考 SQL

```sql
WITH result_table AS (
  SELECT
    strftime('%Y', RE.RENTAL_DATE) AS YEAR,
    strftime('%m', RE.RENTAL_DATE) AS RENTAL_MONTH,
    ST.STORE_ID,
    COUNT(RE.RENTAL_ID) AS count
  FROM
    RENTAL RE
    JOIN STAFF ST ON RE.STAFF_ID = ST.STAFF_ID
  GROUP BY
    YEAR,
    RENTAL_MONTH,
    ST.STORE_ID
),
monthly_sales AS (
  SELECT
    YEAR,
    RENTAL_MONTH,
    STORE_ID,
    SUM(count) AS total_rentals
  FROM
    result_table
  GROUP BY
    YEAR,
    RENTAL_MONTH,
    STORE_ID
),
store_max_sales AS (
  SELECT
    STORE_ID,
    YEAR,
    RENTAL_MONTH,
    total_rentals,
    MAX(total_rentals) OVER (PARTITION BY STORE_ID) AS max_rentals
  FROM
    monthly_sales
)
SELECT
  STORE_ID,
  YEAR,
  RENTAL_MONTH,
  total_rentals
FROM
  store_max_sales
WHERE
  total_rentals = max_rentals
ORDER BY
  STORE_ID;
```

实际返回 **2 行**，**2 个不同元组**。

```json
[[1, "2005", "07", 3342], [2, "2005", "07", 3367]]
```

### 差异行对比

仅模型有 `[1,"2005","07",3334]` 和 `[2,"2005","07",3375]`。仅参考有 `[1,"2005","07",3342]` 和 `[2,"2005","07",3367]`。修订后差异集合为空。

### 可复用判断

遇到输出同名列的多个候选表，先根据题干里的事件主体选择外键路径，再查两个候选路径产生不同值的样本。

[前端工作流 JSON](frontend.json) · [后端工作流 JSON](backend.json) · [本地实跑结果 JSON](result.json) · [返回问题清单](../../README.md)
