# Source cards: Spark 4.x Parquet, JDBC, window dedup, dynamic partition overwrite (M0.2b)
Fetched 2026-12-14. Docs version: Spark 4.3.0 (spark.apache.org/docs/latest). Quotes checked against the fetched pages (curl, tags stripped).

### sp-1 latest release
claim: The latest 4.x feature release is 4.3.0 (announced October 30, 2026).
url: https://spark.apache.org/news/index.html
version: 4.3.0
fetched: 2026-12-14
quote: "We are happy to announce the availability of Apache Spark 4.3.0!"
note: The same news page lists 3.5.10 (Nov 22, 2026) as newest by date, so 4.3.0 is the latest 4.x release, not the latest Spark release. Date line: "October 30, 2026". The downloads page also lists version 4.3.0.

### sp-2 apache/spark image tag
claim: apache/spark has tag `4.3.0` (also `4.3.0-python3`, `4.3.0-java21-python3`; scala2.13, java21, python3, ubuntu).
url: https://github.com/apache/spark-docker/blob/master/versions.json
version: 4.3.0
fetched: 2026-12-14
quote: "4.3.0-scala2.13-java21-python3-ubuntu" / "4.3.0-java21-python3" / "4.3.0-python3" / "4.3.0"
note: The project's own repo (spark-docker), not a spark.apache.org page. Docs page https://spark.apache.org/docs/latest/running-on-kubernetes.html names `apache/spark:<version>` (carried from the data-contract-gate card). Docker Hub tag listing not fetched: unverified.

### sp-3 read Parquet with an explicit schema
claim: DataFrameReader.schema(...) sets the input schema, as a StructType or a DDL string; spark.read.parquet keeps the file's own schema when none is given.
url: https://spark.apache.org/docs/latest/api/python/reference/pyspark.sql/api/pyspark.sql.DataFrameReader.schema.html
version: PySpark 4.3.0
fetched: 2026-12-14
quote: "Specifies the input schema."
quote2: "a pyspark.sql.types.StructType object or a DDL-formatted string"
quote3: "Spark SQL provides support for both reading and writing Parquet files that automatically preserves the schema of the original data." (https://spark.apache.org/docs/latest/sql-data-sources-parquet.html)
note: The schema page does not say how a user schema interacts with Parquet column mismatch; unverified.

### sp-4 JDBC read with driver option
claim: The JDBC source takes a `driver` option (class name); read with spark.read.format("jdbc"); the driver jar must be on the Spark classpath.
url: https://spark.apache.org/docs/latest/sql-data-sources-jdbc.html
version: 4.3.0
fetched: 2026-12-14
quote: "The class name of the JDBC driver to use to connect to this URL."
quote2: "include the JDBC driver for your particular database on the spark classpath" (carried from the data-contract-gate card)
note: `--packages` takes comma-delimited Maven coordinates (https://spark.apache.org/docs/latest/submitting-applications.html); no PostgreSQL driver version is named in Spark docs: unverified.

### sp-5 window row_number
claim: ROW_NUMBER is a ranking window function: "Assigns a unique, sequential number to each row, starting with one" (sql-ref-functions-builtin). The deduplication recipe (row_number() over a partition, filtered to 1) is not in the Spark docs: the docs do not say; do not cite Spark for it.
url: https://spark.apache.org/docs/latest/sql-ref-syntax-qry-select-window.html
version: 4.3.0
fetched: 2026-12-14
quote: "RANK | DENSE_RANK | PERCENT_RANK | NTILE | ROW_NUMBER"
note: The page lists the function; the dedup recipe (filter row_number = 1) is not on it: unverified as a documented recipe.

### sp-6 dynamic partition overwrite
claim: spark.sql.sources.partitionOverwriteMode=dynamic makes INSERT OVERWRITE / overwrite replace only partitions that receive data; default is static; settable per write as option partitionOverwriteMode.
url: https://spark.apache.org/docs/latest/configuration.html (spark.sql.sources.partitionOverwriteMode)
version: 4.3.0
fetched: 2026-12-14
quote: "In dynamic mode, Spark doesn't delete partitions ahead, and only overwrite those partitions that have data written into it at runtime."
quote2: "By default we use static mode to keep the same behavior of Spark prior to 2.3."
quote3: "This can also be set as an output option for a data source using key partitionOverwriteMode (which takes precedence over this setting)"

### sp-7 save modes are not atomic
claim: Overwrite deletes existing data first; save modes take no locks and are not atomic.
url: https://spark.apache.org/docs/latest/sql-data-sources-load-save-functions.html#save-modes
version: 4.3.0
fetched: 2026-12-14 (carried)
quote: "these save modes do not utilize any locking and are not atomic. Additionally, when performing an Overwrite, the data will be deleted before writing out the new data."
