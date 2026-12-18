#!/bin/bash

defaultTempFolder="/tmp/pull-db"
read -p "Download folder [$defaultTempFolder]: " tempFolder
tempFolder=${tempFolder:-$defaultTempFolder}

defaultSourceHost=$PULL_DB_DEFAULT_SOURCE_HOST
read -p "Source host [$defaultSourceHost]: " sourceHost
sourceHost=${sourceHost:-$defaultSourceHost}

defaultSourceDb="ebl"
read -p "Database [$defaultSourceDb]: " sourceDb
sourceDb=${sourceDb:-$defaultSourceDb}

defaultSourceUser=$PULL_DB_DEFAULT_SOURCE_USER
defaultSourcePassword=$PULL_DB_DEFAULT_SOURCE_PASSWORD
read -p "Source user name [$defaultSourceUser]: " sourceUser
read -sp "Source password [${defaultSourcePassword//?/*}]: " sourcePassword
sourceUser=${sourceUser:-$defaultSourceUser}
sourcePassword=${sourcePassword:-$defaultSourcePassword}
echo


defaultTargetHost="localhost:27017"
read -p "Target host [$defaultTargetHost]: " targetHost
targetHost=${targetHost:-$defaultTargetHost}

read -p "Target user name (Leave blank if target has no authentication.): " targetUser
if [ $targetUser ]
then
    read -sp "Target password:" targetPassword
    echo
fi

mkdir -p "$tempFolder" || exit 1

dump_exclusions=()
restore_exclusions=('--nsExclude=*.mediaTiles' '--nsExclude=*.photos.*' '--nsExclude=*.thumbnails.*' '--nsExclude=*.folios.*')
if [[ "${PULL_DB_INCLUDE_MEDIA:-false}" != true ]]; then
    for collection in media.files media.chunks cropped_sign_images; do
        dump_exclusions+=("--excludeCollection=$collection")
        restore_exclusions+=("--nsExclude=*.$collection")
    done
fi

mongodump -h "$sourceHost" \
    "${dump_exclusions[@]}" \
    -d "$sourceDb" \
    --forceTableScan \
    --excludeCollection=changelog \
    --excludeCollection=mediaTiles \
    --excludeCollectionsWithPrefix=folios. \
    --excludeCollectionsWithPrefix=thumbnails. \
    --excludeCollectionsWithPrefix=photos. \
    --excludeCollectionsWithPrefix=fragments_ \
    --excludeCollectionsWithPrefix=texts_ \
    --excludeCollectionsWithPrefix=words_ \
    --excludeCollectionsWithPrefix=signs_ \
    -u $sourceUser -p $sourcePassword \
    --ssl --sslAllowInvalidCertificates \
    -o "$tempFolder" || exit 1


if [ $targetUser ]
then
    mongorestore -h $targetHost \
        -u $targetUser -p $targetPassword \
        --authenticationDatabase $sourceDb \
        --drop \
        "${restore_exclusions[@]}" "$tempFolder"
else
    mongorestore -h $targetHost --drop "${restore_exclusions[@]}" "$tempFolder"
fi
