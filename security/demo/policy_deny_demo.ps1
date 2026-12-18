# SmartBike AI - live demonstration of the Azure Policy controls (nothing is ever created).
# Each case asks Azure Resource Manager to VALIDATE a storage-account deployment in rg-smartbike-dev:
# a non-compliant request is refused by our policies; the compliant one passes validation.
#   powershell -ExecutionPolicy Bypass -File security/demo/policy_deny_demo.ps1
$ErrorActionPreference = "Continue"
$env:PATH += ";C:\Program Files\Microsoft SDKs\Azure\CLI2\wbin"
$rg = "rg-smartbike-dev"
$tpl = Join-Path $PSScriptRoot "storage_test.json"
$tagsFile = Join-Path $env:TEMP "smartbike_tags.json"
'{"project":"smartbike"}' | Set-Content -Path $tagsFile -Encoding ascii

function Test-Case([string]$title, [string]$location, [bool]$withTag, [bool]$publicBlob) {
    Write-Host ""
    Write-Host "=== $title ===" -ForegroundColor Cyan
    Write-Host "    demande : compte de stockage, region=$location, tag project=$(if ($withTag) {'oui'} else {'NON'}), acces public=$(if ($publicBlob) {'OUI'} else {'non'})"
    $params = @("location=$location")
    if ($withTag) { $params += "tags=@$tagsFile" }
    if ($publicBlob) { $params += "publicBlob=true" }
    $out = az deployment group validate -g $rg --template-file $tpl --parameters $params -o json 2>&1 | Out-String
    if ($out -match '"policyAssignmentName":\s*"([^"]+)"' -or $out -match 'policyAssignment\\":\{\\"name\\":\\"([^\\]+)') {
        Write-Host "    REFUSE par la politique : $($Matches[1])" -ForegroundColor Red
        if ($out -match 'RequestDisallowedByPolicy') { Write-Host "    code : RequestDisallowedByPolicy (effet deny)" -ForegroundColor Red }
    } elseif ($out -match 'RequestDisallowedByAzure') {
        Write-Host "    REFUSE par la restriction de l'abonnement etudiant (RequestDisallowedByAzure)" -ForegroundColor Red
    } elseif ($out -match '"provisioningState":\s*"Succeeded"') {
        Write-Host "    ACCEPTE (validation reussie) : la demande respecte les 3 politiques" -ForegroundColor Green
    } else {
        Write-Host $out
    }
}

Write-Host "SmartBike AI - controles Azure Policy sur $rg (validation seulement : aucune ressource creee)" -ForegroundColor White
Test-Case "1. Region hors de la zone autorisee (residence des donnees)" "norwayeast" $true $false
Test-Case "2. Ressource sans tag 'project' (suivi des couts)" "germanywestcentral" $false $false
Test-Case "3. Stockage avec acces public aux blobs" "germanywestcentral" $true $true
Test-Case "4. Temoin conforme" "germanywestcentral" $true $false
Write-Host ""
Write-Host "Comptes de stockage presents dans $rg (aucun nouveau) :" -ForegroundColor White
az storage account list -g $rg --query "[].name" -o tsv
Remove-Item $tagsFile -ErrorAction SilentlyContinue
