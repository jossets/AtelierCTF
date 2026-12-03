**Qu‘est-ce que le grok ?**

Le terme original est en fait assez récent - inventé par Robert A. Heinlein dans son livre Stranger in a Strange Land (1961).
Il fait référence au fait de comprendre quelque chose au point de s‘y être immergé. 

C‘est un nom approprié pour le langage grok et le plugin grok de Logstash, qui modifient l‘information dans un format et l‘immergent dans un autre (JSON, en particulier). 

Il existe déjà quelques centaines de modèles Grok pour les logs: https://github.com/logstash-plugins/logstash-patterns-core/tree/main/patterns

**Format**
En termes simples, grok est un moyen de faire correspondre une ligne à une expression régulière, de mapper des parties spécifiques de la ligne dans des champs dédiés et d‘effectuer des actions basées sur ce mappage.

%{PATTERN:FieldName}

PATTERN: motif dans le texte 
Fieldname: SEMANTIC id donné au champ extrait des logs
