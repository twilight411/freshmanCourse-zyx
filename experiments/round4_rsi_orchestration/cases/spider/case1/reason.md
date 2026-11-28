# Spider 2.0-Lite · local163

**education_business** · **基线错误** · **主因 Analytical & Structural** · DeepSeek Flash · 思考 high

**英文题干**　Which university faculty members' salaries are closest to the average salary for their respective ranks? Please provide the ranks, first names, last names, and salaries.university

**中文题干**　哪些大学教职员工的薪资最接近其各自职称的平均薪资？请提供职称、名、姓和薪资。

**题目究竟想问什么**　按职级计算本级平均薪资，再找绝对差最小的教员。若两人的差值相同，两人都满足“最接近”。

**表关系**　`university_faculty(FacRank, FacFirstName, FacLastName, FacSalary)` 提供分组、排名和投影所需的字段。

本地审阅记录未标记题意歧义。

## Text-to-SQL 错误归因与真实执行核查

**执行现象**　原查询 3 行，调整后与参考各 4 行。原查询漏了一个并列最优的教员。

**复核结论**　原查询用 `ROW_NUMBER()` 为同差值记录强行编号，`rn = 1` 每个职级只保留一人。修订保留职级分组及绝对差排序，改用 `RANK()`。

### 实库数据验证证据

实库中 ASSC 组的均值为 72,500，LEONARD FIBON 的 70,000 和 JULIA MILLS 的 75,000 各偏离 2,500。原查询只返回前者，修订和参考均返回两人。

### SQL 子句级变化

保持 AVG 的分组键和四列输出。修订把窗口函数从 ROW_NUMBER 改成 RANK。参考 SQL 独立通过每组 MIN(Diff) 回连实现同样的取并列语义。

## Prediction SQL、调整后 SQL、参考 SQL 与真实执行结果

### 模型预测 SQL

```sql
WITH rank_avg AS (
    SELECT FacRank, AVG(FacSalary) AS avg_salary
    FROM university_faculty
    GROUP BY FacRank
),
closest AS (
    SELECT
        f.FacRank,
        f.FacFirstName,
        f.FacLastName,
        f.FacSalary,
        ROW_NUMBER() OVER (
            PARTITION BY f.FacRank
            ORDER BY ABS(f.FacSalary - r.avg_salary)
        ) AS rn
    FROM university_faculty f
    JOIN rank_avg r
        ON f.FacRank = r.FacRank
)
SELECT
    FacRank,
    FacFirstName,
    FacLastName,
    FacSalary
FROM closest
WHERE rn = 1;
```

实际返回 **3 行**，**3 个不同元组**。

```json
[["ASSC", "LEONARD", "FIBON", 70000], ["ASST", "CRISTOPHER", "COLAN", 40000], ["PROF", "JANE", "SMITH", 110000]]
```

### 调整后 SQL

```sql
WITH rank_avg AS (
    SELECT FacRank, AVG(FacSalary) AS avg_salary
    FROM university_faculty
    GROUP BY FacRank
),
closest AS (
    SELECT
        f.FacRank,
        f.FacFirstName,
        f.FacLastName,
        f.FacSalary,
        RANK() OVER (
            PARTITION BY f.FacRank
            ORDER BY ABS(f.FacSalary - r.avg_salary)
        ) AS rn
    FROM university_faculty f
    JOIN rank_avg r
        ON f.FacRank = r.FacRank
)
SELECT
    FacRank,
    FacFirstName,
    FacLastName,
    FacSalary
FROM closest
WHERE rn = 1;
```

实际返回 **4 行**，**4 个不同元组**。

```json
[["ASSC", "LEONARD", "FIBON", 70000], ["ASSC", "JULIA", "MILLS", 75000], ["ASST", "CRISTOPHER", "COLAN", 40000], ["PROF", "JANE", "SMITH", 110000]]
```

### 存档参考 SQL

```sql
WITH AvgSalaries AS (
    SELECT
        facrank AS FacRank,
        AVG(facsalary) AS AvSalary
    FROM
        university_faculty
    GROUP BY
        facrank
),
SalaryDifferences AS (
    SELECT
        university_faculty.facrank AS FacRank,
        university_faculty.facfirstname AS FacFirstName,
        university_faculty.faclastname AS FacLastName,
        university_faculty.facsalary AS Salary,
        ABS(university_faculty.facsalary - AvgSalaries.AvSalary) AS Diff
    FROM
        university_faculty
    JOIN
        AvgSalaries ON university_faculty.facrank = AvgSalaries.FacRank
),
MinDifferences AS (
    SELECT
        FacRank,
        MIN(Diff) AS MinDiff
    FROM
        SalaryDifferences
    GROUP BY
        FacRank
)
SELECT
    s.FacRank,
    s.FacFirstName,
    s.FacLastName,
    s.Salary
FROM
    SalaryDifferences s
JOIN
    MinDifferences m ON s.FacRank = m.FacRank AND s.Diff = m.MinDiff;
```

实际返回 **4 行**，**4 个不同元组**。

```json
[["ASSC", "JULIA", "MILLS", 75000], ["ASSC", "LEONARD", "FIBON", 70000], ["ASST", "CRISTOPHER", "COLAN", 40000], ["PROF", "JANE", "SMITH", 110000]]
```

### 差异行对比

原查询相对参考少 `["ASSC", "JULIA", "MILLS", 75000]`。调整后的差异集合为空。参考结果中两条 ASSC 的顺序不同，集合比较允许这个差异。

### 可复用判断

同库的“最接近组均值”“每组最大”等题，先确认并列口径，再选择 RANK、极值回连或有显式决胜键的 ROW_NUMBER。

[前端工作流 JSON](frontend.json) · [后端工作流 JSON](backend.json) · [本地实跑结果 JSON](result.json) · [返回问题清单](../../README.md)
