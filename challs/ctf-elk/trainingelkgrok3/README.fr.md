Sample data: 2024-07-11T21:23:12.000+00:00 INFO [IUTBlagnac.com.ELK.Flag]:Secret number is 426700912b
Grok pattern: %{TIMESTAMP_ISO8601:timestamp} %{LOGLEVEL:log-level} \[%{DATA:class}\]:%{GREEDYDATA:message}
Pressez Simulate
Les données structurées apparaissent au format:

Le flag correspond au contenu du champ message
