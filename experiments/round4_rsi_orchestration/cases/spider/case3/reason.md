# Spider 2.0-Lite · local065

**modern_data** · **基线错误** · **主因 Predicate & Filtering** · DeepSeek Flash · 思考 high

**英文题干**　Calculate the total income from Meat Lovers pizzas priced at $12 and Vegetarian pizzas at $10. Include any extra toppings charged at $1 each. Ensure that canceled orders are filtered out. How much money has Pizza Runner earned in total?

**中文题干**　若 Meat Lovers 披萨每份 12 美元、Vegetarian 每份 10 美元且每项额外配料加收 1 美元，计算未取消订单的总收入。

**题目究竟想问什么**　用未取消订单的每份披萨计基础售价和额外配料费用，最后加总。

**表关系**　`pizza_clean_customer_orders.pizza_id → pizza_names.pizza_id` 提供菜名，订单通过 `order_id` 连接履约表检查 `cancellation`。

本地审阅记录未标记题意歧义。

## Text-to-SQL 错误归因与真实执行核查

**执行现象**　三路查询各 1 行。原查询收入为 34，修订和本地参考 SQL 均为 142。

**复核结论**　题面写 “Meat Lovers”，表里写 “Meatlovers”。CASE 的文本比较没有匹配，九份该款未取消披萨的基础价全部落入 ELSE 0。

### 实库数据验证证据

实库中 `pizza_names` 的 ID 1 为 `Meatlovers`，ID 2 为 `Vegetarian`。查询未取消订单后得到九份 ID 1 披萨，补计 9 × 12 = 108 美元，总额从 34 变成 142。

### SQL 子句级变化

只更改第一个 CASE 的文字值，连接、取消订单过滤与配料计数均保持。存档参考 SQL 通过披萨 ID 计价并用递归 CTE 拆分配料。

## Prediction SQL、调整后 SQL、参考 SQL 与真实执行结果

### 模型预测 SQL

```sql
SELECT SUM(
    CASE
        WHEN pn.pizza_name = 'Meat Lovers' THEN 12
        WHEN pn.pizza_name = 'Vegetarian' THEN 10
        ELSE 0
    END
    +
    CASE
        WHEN co.extras IS NULL OR TRIM(co.extras) = '' THEN 0
        ELSE LENGTH(co.extras) - LENGTH(REPLACE(co.extras, ',', '')) + 1
    END
) AS total_income
FROM pizza_clean_customer_orders AS co
JOIN pizza_names AS pn
    ON co.pizza_id = pn.pizza_id
JOIN pizza_clean_runner_orders AS ro
    ON co.order_id = ro.order_id
WHERE ro.cancellation IS NULL;
```

实际返回 **1 行**，**1 个不同元组**。

```json
[[34]]
```

### 调整后 SQL

```sql
SELECT SUM(
    CASE
        WHEN pn.pizza_name = 'Meatlovers' THEN 12
        WHEN pn.pizza_name = 'Vegetarian' THEN 10
        ELSE 0
    END
    +
    CASE
        WHEN co.extras IS NULL OR TRIM(co.extras) = '' THEN 0
        ELSE LENGTH(co.extras) - LENGTH(REPLACE(co.extras, ',', '')) + 1
    END
) AS total_income
FROM pizza_clean_customer_orders AS co
JOIN pizza_names AS pn
    ON co.pizza_id = pn.pizza_id
JOIN pizza_clean_runner_orders AS ro
    ON co.order_id = ro.order_id
WHERE ro.cancellation IS NULL;
```

实际返回 **1 行**，**1 个不同元组**。

```json
[[142]]
```

### 存档参考 SQL

```sql
WITH get_extras_count AS (
    WITH RECURSIVE split_extras AS (
        SELECT
            order_id,
            TRIM(SUBSTR(extras, 1, INSTR(extras || ',', ',') - 1)) AS each_extra,
            SUBSTR(extras || ',', INSTR(extras || ',', ',') + 1) AS remaining_extras
        FROM
            pizza_clean_customer_orders
        UNION ALL
        SELECT
            order_id,
            TRIM(SUBSTR(remaining_extras, 1, INSTR(remaining_extras, ',') - 1)) AS each_extra,
            SUBSTR(remaining_extras, INSTR(remaining_extras, ',') + 1)
        FROM
            split_extras
        WHERE
            remaining_extras <> ''
    )
    SELECT
        order_id,
        COUNT(each_extra) AS total_extras
    FROM
        split_extras
    GROUP BY
        order_id
),
calculate_totals AS (
    SELECT
        t1.order_id,
        t1.pizza_id,
        SUM(
            CASE
                WHEN pizza_id = 1 THEN 12
                WHEN pizza_id = 2 THEN 10
            END
        ) AS total_price,
        t3.total_extras
    FROM
        pizza_clean_customer_orders AS t1
    JOIN
        pizza_clean_runner_orders AS t2
    ON
        t2.order_id = t1.order_id
    LEFT JOIN
        get_extras_count AS t3
    ON
        t3.order_id = t1.order_id
    WHERE
        t2.cancellation IS NULL
    GROUP BY
        t1.order_id,
        t1.pizza_id,
        t3.total_extras
)
SELECT
    SUM(total_price) + SUM(total_extras) AS total_income
FROM
    calculate_totals;
```

实际返回 **1 行**，**1 个不同元组**。

```json
[[142]]
```

### 差异行对比

仅模型有 `[34]`，本地 SQL 参考为 `[142]`，修订后差异集合为空。随题参考文件 `local065_a.csv` 为 144，`local065_b.csv` 为 142。本地 SQL 与后一参考一致，前一参考的数值来源尚未复核。

### 可复用判断

同库的名称筛选或分档计价，先抽查实际存储值，再使用稳定的 ID 或准确字面量。保留题面与存储值之间的映射证据。

[前端工作流 JSON](frontend.json) · [后端工作流 JSON](backend.json) · [本地实跑结果 JSON](result.json) · [返回问题清单](../../README.md)
