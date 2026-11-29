# Import de données protocolées en utilisant le module Import

Depuis la version 2.17.0 de GeoNature, un ensemble de fonctionnalités ont été ajoutées permettant d'importer des données de sites, visites et/ou observations depuis des fichiers CSV dans le module Monitoring, en s'appuyant sur le module Import de GeoNature.

> [!NOTE]
> Ce développement a été réalisé dans le cadre d’un financement de PatriNat et du ministère de la Transition écologique, avec Natural Solutions et le Parc national des Écrins en charge des travaux d'intégration dans le module Monitoring.

## Pré-requis

- Disposer de la version 2.17.0 (ou plus) de GeoNature

## Compatibilité avec les protocoles

- L'import Monitoring permet uniquement d'importer des sites, des visites et des observations.
- Les instructions en JavaScript (JS) utilisées pour paramétrer un champ d'une entité (site, visite, observation) ne sont pas encore prises en compte. Ces instructions sont autorisées dans les propriétés `hidden` et `required`. À ce jour :

  - Si l'affichage d'un champ (propriété `hidden`) est conditionné par une instruction en JS, il est toujours affiché dans les champs de l'import.
  - Si l'obligation d'un champ (propriété `required`) est conditionnée par une instruction en JS, ce dernier n'est **pas obligatoire** dans l'import, puisque la condition ne peut pas être évaluée côté serveur. Il en est de même pour un champ obligatoire (`required: true`) dont l'affichage (`hidden`) est conditionné par une instruction en JS.

  Des développements sont en cours pour que ces conditions en JS deviennent utilisables dans le module Monitoring et dans le module Import.

## Champs à valeurs multiples

Certains champs acceptent plusieurs valeurs (propriété `multiple: true`, widgets `multiselect`, `checkbox`, etc.). Dans le fichier CSV, ces valeurs sont renseignées dans une même cellule, **séparées par une virgule** (ex. : `Cercle, Point`). Un tableau JSON (ex. : `["Cercle", "Point"]`) est également accepté.

- Pour les champs de type nomenclature à valeurs multiples (widget `nomenclature` ou `datalist` dont l'`api` est `nomenclatures/nomenclature/<TYPE>`), chaque valeur de la cellule est proposée séparément lors de l'étape de correspondance des nomenclatures. Une ligne est en erreur (`INVALID_NOMENCLATURE`) si au moins une de ses valeurs ne correspond à aucune nomenclature.
  > ⚠️ La prise en charge des `datalist` de nomenclatures (type lu dans l'URL de l'`api`) est **dépréciée** et sera supprimée dans une prochaine version. Utilisez de préférence le widget `nomenclature` avec le paramètre `code_nomenclature_type`.
- Une cellule vide d'un champ à valeurs multiples signifie « aucune valeur » (ex. : un arbre sans marquage) : elle n'est pas proposée lors de l'étape de correspondance des nomenclatures et le champ reste vide. Si le champ est obligatoire (ex. : « Type(s) de site »), la ligne est en erreur (`MISSING_VALUE`).
- Pour les champs nomenclature à valeur unique, la valeur vide est proposée lors de l'étape de correspondance des nomenclatures. Elle peut être associée à une nomenclature (ex. : « Non renseigné »), ou au choix « Aucune valeur (laisser vide) » lorsque la nomenclature ne contient pas de valeur adaptée (ex. : une essence non renseignée) : le champ reste alors vide, sauf s'il est obligatoire (`MISSING_VALUE`).

## Types de site

Le champ « Type(s) de site » (`types_site`) peut être renseigné depuis le fichier, avec un ou plusieurs types de site par cellule (séparés par une virgule). Les types de site sont des nomenclatures `TYPE_SITE` : les valeurs du fichier sont mises en correspondance avec les types de site lors de l'étape de correspondance des nomenclatures. Seuls les types de site associés au sous-module sont acceptés.

Les champs définis dans la configuration d'un type de site ne sont obligatoires que pour les sites de ce type : par exemple, un champ obligatoire du type de site « Arbres à loges » n'est demandé que pour les sites de type « Arbres à loges ».

## Champs taxonomiques

Un champ de type `taxonomy` est vérifié à partir de sa propre liste de taxons (propriété `id_list`) si elle est définie, sinon à partir de la liste de taxons du sous-module.

## Import dans des entités existantes

Il est possible d'importer des visites et/ou des observations dans des sites et/ou visites déjà présents en base : il suffit de renseigner l'UUID de l'entité parente existante (ex. : colonne `uuid_base_site` pour des visites, `uuid_base_visit` pour des observations). Les lignes faisant référence à une entité déjà existante ne la recréent pas (avertissement `SKIP_EXISTING_UUID`), même si les autres champs de cette entité ne sont pas renseignés.

Si vous souhaitez importer des données dans une entité précise, un bouton "Importer" se trouve dans la fiche détail de chaque site et de chaque visite.

## Comment importer les données ?

Un import peut être lancé de deux façons : **depuis le module Import** directement, ou **depuis une entité parente**, _i.e._ importer des visites depuis un site, ou des observations depuis une visite (accessible depuis le bouton `Importer` dans le module Monitoring, cf. image ci-dessous). Dans ce cas, les données importées seront automatiquement associées à l'objet depuis lequel on importe.

![Illustration du bouton importer dans le module monitoring](./images/import/import_import_from_monitoring.png)

Toutes les entités à importer doivent figurer dans un seul et même fichier CSV, selon le format défini dans la documentation GeoNature. Vous pouvez trouver un exemple ici pour Occhab, ayant une logique similaire au niveau du lien entre les sites, leurs visites et leurs observations : [Exemple de fichier CSV](https://docs.geonature.fr/user-manual.html#exemple-de-fichier-csv-pour-l-import-occhab)

> [!IMPORTANT]
> Pour pouvoir importer des données, il faut disposer des permissions sur l'action C dans le module Import et l'action C dans le sous-module Monitoring concernés.

## Mise en correspondance des observateurs

Depuis la version 2.17.0, l'import permet aussi de mettre en correspondance des observateurs par site et par visite.

### Observateurs des sites

Lors de la saisie d'un site, un champ unique permet de mettre en correspondance un observateur par site. En base de données ce champ est stocké dans la table `gn_monitoring.t_base_sites` dans la colonne `id_inventor`. Si vous ne mappez pas un observateur, la colonne `id_inventor` ne sera pas remplie.

### Observateurs des visites

Lors de la saisie d'une visite, deux champs paramétrables sont disponibles. L'un permet de sélectionner des utilisateurs dans une liste et l'autre permet d'indiquer les observateurs dans un champ texte. Dans le premier cas, la table de correspondance `gn_monitoring.cor_visit_observer` est remplie automatiquement, et dans le second cas, c'est la colonne `observer_txt` qui est remplie. Il est conseillé dans la documentation que seul un des deux champs soit utilisé.

Dans le cadre de l'import, seuls les observateurs renseignés dans les champs "Observateurs" de type liste (1er cas) seront utilisés pour la mise en correspondance avec les utilisateurs existants dans l'instance GeoNature.

## Activation de l'import dans un protocole de suivi Monitoring

Pour pouvoir importer des données d'un sous-module Monitoring, il faut d'abord que ledit sous-module soit configuré (une liste d'observateurs, au moins un jeu de données et une liste de taxons doivent lui être associés, et l'affichage des taxons doit être renseigné). Si ce n'est pas le cas, rendez-vous dans la section dédiée du sous-module, accessible depuis le bouton `Éditer le module`.

Une fois le sous-module configuré, il suffit de lancer la commande `geonature monitorings process_import <module_code>`.

Une fois la commande exécutée, le sous-module devient accessible dans la liste des destinations du module Import :

![Image qui montre l'affichage de la destination nouvellement créée à l'issue de la commande process_import](./images/import/import_destination_available.png)

Les utilisateurs qui peuvent importer des données dans un sous-module Monitoring sont ceux qui ont des permissions de création sur ce sous-module ainsi que sur le module Import.

> [!IMPORTANT]
> À ce jour, les permissions d'import ne prennent pas en compte le détail des permissions définies au niveau de chaque entité (sites, visites et/ou observations). Si l'utilisateur a la permission de créer une des trois entités (visite, sites ou observations) alors il est autorisé à créer un import de sites, visites et observations.

Pour en savoir plus sur le fonctionnement du module Import, voir sa documentation sur <https://docs.geonature.fr/user-manual.html#import>

## En cas de mise à jour du sous-module

En cas de mise à jour de la configuration d'un sous-module, il faut relancer la commande suivante pour répercuter dans la table `gn_imports.bib_fields`, les modifications de la définition des champs additionnels des sites, visites et observations : `geonature monitorings process_import <module_code>`.
