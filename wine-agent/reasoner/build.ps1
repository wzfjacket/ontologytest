$ErrorActionPreference = 'Stop'
$reasonerRoot = $PSScriptRoot
$classesDir = Join-Path $reasonerRoot 'classes'
$libDir = Join-Path $reasonerRoot 'lib'
New-Item -ItemType Directory -Force -Path $classesDir, $libDir | Out-Null
$protegeRoot = 'F:\ontology\Protege-5.6.9'
$extractedLibs = 'C:\Users\P51\Documents\Codex\2026-11-30\new-chat\work\wine_validation_libs'
if (-not (Test-Path -LiteralPath (Join-Path $libDir 'owlapi-osgidistribution.jar'))) {
    $requiredBundles = @('owlapi-osgidistribution.jar','guava.jar','slf4j-api.jar','logback-classic.jar','logback-core.jar','javax.inject.jar','org.apache.servicemix.bundles.javax-inject.jar','commons-io.jar','JavaEWAH.jar')
    foreach ($bundle in $requiredBundles) {
        $source = Join-Path (Join-Path $protegeRoot 'bundles') $bundle
        if (Test-Path -LiteralPath $source) { Copy-Item -LiteralPath $source -Destination $libDir -Force }
    }
    Copy-Item -LiteralPath (Join-Path $protegeRoot 'plugins\org.semanticweb.hermit-1.4.3.456.jar') -Destination $libDir -Force
    Get-ChildItem -LiteralPath $extractedLibs -Filter '*.jar' | ForEach-Object { Copy-Item -LiteralPath $_.FullName -Destination $libDir -Force }
}
& javac -encoding UTF-8 -d $classesDir -cp "$libDir\*" (Join-Path $reasonerRoot 'src\WineReasonerBridge.java')
if ($LASTEXITCODE -ne 0) { throw "Java compilation failed with exit $LASTEXITCODE" }
Copy-Item -LiteralPath (Join-Path $reasonerRoot 'logback.xml') -Destination $classesDir -Force
Write-Output "Compiled WineReasonerBridge in $classesDir"
