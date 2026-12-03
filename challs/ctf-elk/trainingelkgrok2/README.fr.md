Pour tester vos filtres GROK, dans la barre en haut, recherchez: Grok debugger

Vous pouvez aller en:  http://localhost:5601/app/dev_tools#/grokdebugger 

Sample data: 10.0.0.12 GET /etc/password 563 24
Grok pattern: %{IP:client} %{WORD:method} %{URIPATHPARAM:request} %{NUMBER:bytes} %{NUMBER:duration}
Pressez Simulate
Les données structurées apparaissent au format:
