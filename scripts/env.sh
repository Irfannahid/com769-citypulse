# CityPulse shared settings for Cloud Shell
# load with: source <(curl -s https://raw.githubusercontent.com/Irfannahid/com769-citypulse/main/scripts/env.sh)

az account set --subscription "Azure for Students"

export RG=rg-citypulse
# switzerlandnorth and austriaeast both refused a new Cosmos account on 30 Dec (high demand),
# polandcentral worked, so functions, Cosmos and Blob all sit there
export LOC=polandcentral
# the three F0 AI accounts were already made here and are only called on upload
export AI_LOC=switzerlandnorth
export APP=citypulse
export SUFFIX=q4mz

export ST=st${APP}${SUFFIX}
export COSMOS=cosmos-${APP}-${SUFFIX}
export COSMOS_DB=appdb
export FUNC_STG=func-${APP}-stg-${SUFFIX}
export FUNC_PROD=func-${APP}-prod-${SUFFIX}
export TRANS=trans-${APP}-${SUFFIX}
export VISION=vision-${APP}-${SUFFIX}
export SAFETY=safety-${APP}-${SUFFIX}
export GH_IDENTITY=id-gh-${APP}

# numeric ids, github puts these in the OIDC subject now
export GH_OWNER=Irfannahid
export GH_REPO=com769-citypulse
export GH_OWNER_ID=39634400
export GH_REPO_ID=1518199522

# connection strings are fetched quietly into variables, never echoed
load_secrets() {
  STORAGE_CONN=$(az storage account show-connection-string -n "$ST" -g "$RG" --query connectionString -o tsv 2>/dev/null)
  COSMOS_CONN=$(az cosmosdb keys list -n "$COSMOS" -g "$RG" --type connection-strings --query "connectionStrings[0].connectionString" -o tsv 2>/dev/null)
  export STORAGE_CONN COSMOS_CONN
  # quick check so an empty value is noticed straight away (cost Sazzad a silent failure)
  [ -n "$STORAGE_CONN" ] && echo "storage conn loaded" || echo "storage conn EMPTY"
  [ -n "$COSMOS_CONN" ] && echo "cosmos conn loaded" || echo "cosmos conn EMPTY"
}

echo "citypulse env loaded: $RG in $LOC"
