-- Marts built from the Parquet files. Runs in one transaction; see docs/design.md.
-- $parquet is replaced by the glob of the Parquet files.

-- Sign of a row in the balance: deletions (EXC) cancel earlier declarations.
CREATE TEMP MACRO sign_of(t) AS CASE t WHEN 'EXC' THEN -1 ELSE 1 END;

CREATE TEMP VIEW movements AS
SELECT type, file_month::INTEGER AS file_month, competencia_mov AS month,
       saldo_movimentacao AS saldo, uf, secao, cbo2002_ocupacao AS cbo,
       salario, ind_trab_intermitente, ind_aprendiz
FROM read_parquet('$parquet', hive_partitioning = true);

-- Counts per published file and reference month: small, and enough for every vintage.
CREATE TEMP TABLE by_file AS
SELECT type, file_month, month,
       count(*) FILTER (saldo = 1)  AS adm,
       count(*) FILTER (saldo = -1) AS sep
FROM movements GROUP BY ALL;

-- From the file list, not the rows: a month whose files are all empty is still a vintage.
CREATE TABLE vintages AS
SELECT DISTINCT regexp_extract(file, 'file_month=(\d{6})', 1)::INTEGER AS vintage
FROM glob('$parquet') ORDER BY 1;

-- Balance of month M as known at vintage V: every file published up to V.
CREATE TABLE balance_national AS
SELECT v.vintage, f.month,
       sum(sign_of(f.type) * f.adm)::BIGINT AS admissions,
       sum(sign_of(f.type) * f.sep)::BIGINT AS separations,
       (admissions - separations)::BIGINT AS balance
FROM vintages v JOIN by_file f ON f.file_month <= v.vintage AND f.month <= v.vintage
GROUP BY ALL ORDER BY 1, 2;

-- Everything below is at the latest vintage: all files.

CREATE TABLE balance_by_state AS
SELECT m.month, m.uf AS state_code, u.name AS state,
       sum(sign_of(m.type) * (m.saldo = 1)::INT)::BIGINT AS admissions,
       sum(sign_of(m.type) * (m.saldo = -1)::INT)::BIGINT AS separations,
       (admissions - separations)::BIGINT AS balance
FROM movements m LEFT JOIN ref_uf u ON u.code = m.uf
GROUP BY ALL ORDER BY 1, 2;

CREATE TABLE balance_by_sector AS
SELECT m.month, m.secao AS sector_code, s.name AS sector,
       sum(sign_of(m.type) * (m.saldo = 1)::INT)::BIGINT AS admissions,
       sum(sign_of(m.type) * (m.saldo = -1)::INT)::BIGINT AS separations,
       (admissions - separations)::BIGINT AS balance
FROM movements m LEFT JOIN ref_secao s ON s.code = m.secao
GROUP BY ALL ORDER BY 1, 2;

CREATE TABLE balance_by_occupation AS
SELECT m.month, m.cbo AS occupation_code, o.name AS occupation,
       sum(sign_of(m.type) * (m.saldo = 1)::INT)::BIGINT AS admissions,
       sum(sign_of(m.type) * (m.saldo = -1)::INT)::BIGINT AS separations,
       (admissions - separations)::BIGINT AS balance
FROM movements m LEFT JOIN ref_cbo o ON o.code = m.cbo
GROUP BY ALL ORDER BY 1, 2;

-- Tech occupations, grouped by CBO family (first four digits), per state and for
-- the whole country (state_code NULL; medians cannot be added up across states).
-- Median wage: admissions declared on time or late (deletions cannot be matched
-- to rows), monthly wage above zero, excluding intermittent work and apprentices.
CREATE TABLE tech_jobs AS
SELECT m.month, f.code AS family_code, any_value(f.name) AS family,
       m.uf AS state_code, any_value(u.name) AS state,
       sum(sign_of(m.type) * (m.saldo = 1)::INT)::BIGINT AS admissions,
       sum(sign_of(m.type) * (m.saldo = -1)::INT)::BIGINT AS separations,
       (admissions - separations)::BIGINT AS balance,
       round(median(m.salario) FILTER (
           m.type <> 'EXC' AND m.saldo = 1 AND m.salario > 0
           AND m.ind_trab_intermitente <> '1' AND m.ind_aprendiz <> '1'), 2) AS median_admission_wage
FROM movements m
JOIN ref_tech_family f ON f.code = left(m.cbo, 4)
LEFT JOIN ref_uf u ON u.code = m.uf
GROUP BY GROUPING SETS ((m.month, f.code, m.uf), (m.month, f.code))
ORDER BY 1, 2, 4 NULLS FIRST;
