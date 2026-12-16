<#
.SYNOPSIS
    Updates the platform folder inside a client's repository to the tip of our master, and commits only that folder
    to your own branch (docs\VDI-SETUP.md Part 2).

.DESCRIPTION
    Two folders on the machine:
      - the source folder: a separate, pristine clone of our repository, on master, used only as the source of
        copies. Never the repository we work in: the script stops unless the source folder is on master, follows
        origin/master, and has no local commits or changes.
      - the platform folder: a folder inside the client's repository, which other people also work in, on their
        own branches; or the root of a repository dedicated to the platform, laid out exactly as ours. The path
        given decides which. At the root the whole repository is the platform: our files of the same name
        (.gitignore, README.md, .gitattributes, ...) replace the client's, each listed; files that were never
        ours are kept, and listed; .git is never copied or touched, and .env files are always kept. Our .git never
        goes there.

    Installations follow our master: every commit on master passes the full test suites (CLAUDE.md rule 17). Tags
    are reference points the owner creates by hand; the script neither needs nor installs one.

    It runs on the client's machine, or on ours when the client's environment cannot reach our git: then the
    client's repository is a local clone on our machine and -Push delivers master's files to the client's branch
    (docs\VDI-SETUP.md, "Delivering to a client from our machine"). Either way only files are copied: our history
    and tags never go into the client's repository, and only -Branch is pushed.

    It runs only from the source folder: C:\MP\source\scripts\update-platform.ps1. It is ours alone, like every path
    scripts\our-side-only.txt lists (docs\VDI-SETUP.md, "Our delivery tooling stays on our side"): never copied into
    the platform folder, and removed from it when an earlier delivery put it there. A copy run from anywhere but the
    source folder stops, naming the one to run.

    In order, stopping with a plain message at the first problem:
      1. The client repository must be on -Branch, and the platform folder must have no uncommitted changes
         (both are named when not). The client branch is updated with git pull --ff-only.
      2. The source folder must be a clone of our repository on master, following origin/master, with no local
         commits or changes. Our master is fetched. When the client's branch has commits in the platform folder,
         made since the latest delivery, that our repository has not imported (scripts\import-client-changes.ps1
         records each import's client commit in a Client-Commit trailer), they are listed under a warning that
         the delivery overwrites their changes to our files, and the delivery carries on. Deliveries, which write
         PLATFORM_SOURCE.json, do not count, nor does a commit that only touches paths ours alone.
      3. The installed commit must be known: a platform folder that already has files needs a PLATFORM_SOURCE.json
         whose commit the source folder holds, or the update is refused, changing nothing. A first install needs
         none: an empty folder, or a repository root where PLATFORM_SOURCE.json has never been, neither on disk
         nor in its history. Never backwards: origin's master must descend from the installed commit
         and from the source folder's own master. A rewritten history, or a platform installed from another
         branch, is refused, saying why, with both folders left as they were. -AllowDowngrade installs it
         anyway, after listing what will be lost. Then the source folder is brought to origin's master with
         git pull --ff-only (with -AllowDowngrade over a rewritten history, git reset --hard to it).
      4. The source is copied into the platform folder with robocopy, leaving out .git, .venv, node_modules, .env
         files, every path ours alone (scripts\our-side-only.txt) and every installation-specific extension folder
         (backend\app\extensions\<package>\, with an extension.json) that -IncludeExtension does not name by its id.
         The delivery lists the extensions it included and the ones it left out. robocopy's exit codes 0 to 7 mean
         success.
      5. Files we deleted or renamed are removed: only files that were in the installed commit and are not in the
         new one, worked out in the source folder, which holds both (a rename deletes the old name). A file in
         the platform folder that is in neither commit is the client's own: it is kept, and listed as "not part of
         the platform". Every path ours alone that an earlier delivery left there is removed, and listed, and so is
         every file of an extension this delivery leaves out that an earlier delivery put there.
      6. PLATFORM_SOURCE.json is written (scripts\write-platform-source.ps1): the commit, and a tag only if one
         happens to point at it.
      7. Only the platform folder is staged and committed: git add -A -- <folder>, then git commit -- <folder>,
         with our source commit in the message. Nothing outside the folder is ever staged or committed. Every file we
         deliver is staged even when the client's ignore rules match it (a shared repository's .gitignore often
         ignores artifacts/ or bin/): exactly those paths are forced with git add -f, each listed with the rule, and
         nothing else the rules ignore is ever staged. Then every delivered file must be tracked in the client's
         repository and on disk; any that is not is named, with the rule that matched it, and the update stops
         before pushing.
      8. With -Push, only -Branch is pushed.
    Then it tells you to run bootstrap and restart the backend.

    Local files are never touched: .env, .venv, node_modules, the published step programs, and anything else not
    in our source, committed or not. RUNS_DIR and REPOS_DIR live outside the client's repository.

.PARAMETER Source
    The source folder: the pristine clone of our repository, on master.

.PARAMETER Platform
    The platform folder inside the client's repository, or the root of a repository dedicated to the platform.

.PARAMETER Branch
    Your own branch in the client's repository. The script stops if the repository is on any other.

.PARAMETER Push
    Push -Branch (and only it) to origin after committing.

.PARAMETER AllowDowngrade
    Install master even when it does not descend from the installed commit, after listing what will be lost.
    Only when you know why our history changed.

.PARAMETER IncludeExtension
    The ids of the installation-specific extensions to deliver (each folder's extension.json names its id), for an
    installation that uses them (docs\VDI-SETUP.md, "Installation-specific extensions"). Every other extension folder
    is left out. An id master does not have stops the update.

.PARAMETER Force
    Ignored. Kept so a command written for an earlier copy, which stopped for client commits not yet imported,
    still runs: those commits are now listed under a warning, and the delivery carries on.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File C:\MP\source\scripts\update-platform.ps1 -Source C:\MP\source -Platform C:\Client\Repo\modernization-platform -Branch rohit/modernization-platform
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Source,
    [Parameter(Mandatory)][string]$Platform,
    [Parameter(Mandatory)][string]$Branch,
    [switch]$Push,
    [switch]$AllowDowngrade,
    [string[]]$IncludeExtension = @(),
    [switch]$Force
)

$ErrorActionPreference = 'Continue'   # git writes progress to stderr; every exit code is checked instead
$OutputEncoding = New-Object Text.UTF8Encoding($false)   # paths piped to git (check-ignore --stdin) as UTF-8

function Stop-Update([string]$why) {
    Write-Host ''
    Write-Host "Stopped: $why" -ForegroundColor Red
    Write-Host 'Nothing was committed.'
    exit 1
}

# Runs git in a folder; returns its output lines. Call it inside @( ): PowerShell unrolls a one-line result to
# a string, whose [0] would be its first character. Stops the update, with git's own message, when it fails.
# Not named Git: PowerShell names are case-insensitive, and a function named Git would shadow git.exe.
function Invoke-Git([string]$folder, [string[]]$arguments, [string]$what) {
    $output = & git -C $folder @arguments 2>&1
    if ($LASTEXITCODE -ne 0) {
        Stop-Update "$what failed: git $($arguments -join ' ')`n$(($output | Out-String).Trim())"
    }
    return @($output | ForEach-Object { "$_" })
}

# The paths among $paths (relative to the platform folder) that the client's ignore rules match: {path: "source:line:
# pattern"}. Without -NoIndex, a path git already tracks is never reported (ignore rules do not apply to it). A
# negated rule ("!pattern") that matched last means not ignored. Paths go to git on stdin as UTF-8, NUL-separated
# (-z): PowerShell ends what it pipes with a line break, which would otherwise become part of the last path, and may
# start it with a byte-order mark, which "." absorbs.
function Get-Ignored([string[]]$paths, [switch]$NoIndex) {
    $found = [ordered]@{}
    if (-not $paths -or $paths.Count -eq 0) { return $found }
    $arguments = @('-C', $top, 'check-ignore', '--stdin', '-z', '-v') + $(if ($NoIndex) { @('--no-index') } else { @() })
    $out = (@('.' + "`0" + (($paths | ForEach-Object { "$prefix$_" }) -join "`0") + "`0" | & git @arguments 2>$null) -join "`n")
    $fields = $out -split "`0"
    for ($i = 0; $i + 3 -lt $fields.Count; $i += 4) {
        $source, $line, $pattern, $path = $fields[$i..($i + 3)]
        $path = $path.TrimStart([char]0xFEFF)
        if ($path -and $pattern -and -not $pattern.StartsWith('!')) { $found[$path.Substring($prefix.Length)] = "${source}:${line}:$pattern" }
    }
    return $found
}

function Test-Commit([string]$folder, [string]$commit) {
    $type = & git -C $folder cat-file -t $commit 2>$null
    return $LASTEXITCODE -eq 0 -and "$type".Trim() -eq 'commit'
}

$Source = (Resolve-Path -LiteralPath $Source).Path.TrimEnd('\')
$Platform = (Resolve-Path -LiteralPath $Platform).Path.TrimEnd('\')

# ---- 0. Only from the source folder: this script is ours alone (scripts\our-side-only.txt). A copy anywhere else,
# such as one an earlier delivery left in a platform folder, stops here, naming the one to run. Compared as git sees
# the two folders: a path can be written more than one way on Windows.
$here = "$(& git -C $PSScriptRoot rev-parse --show-toplevel 2>$null)".Trim()
$sourceRoot = "$(& git -C $Source rev-parse --show-toplevel 2>$null)".Trim()
$hereIsSource = $here -and $sourceRoot -and ($here -eq $sourceRoot) -and
    ("$(& git -C $PSScriptRoot rev-parse --show-prefix 2>$null)".Trim() -eq 'scripts/')
if (-not $hereIsSource) {
    Stop-Update ("this copy of update-platform.ps1 ($PSCommandPath) is not the source folder's. Our delivery tooling runs " +
        "only from our side, never from a client's copy of the platform (docs\VDI-SETUP.md, `"Our delivery tooling stays " +
        "on our side`"). Run the source folder's own:`n  powershell -ExecutionPolicy Bypass -File `"$Source\scripts\update-platform.ps1`" " +
        "-Source `"$Source`" -Platform `"$Platform`" -Branch $Branch")
}

# ---- 1. The client repository: the right branch, and a clean platform folder
# Where the platform folder sits in its repository comes from git itself (--show-prefix), never from comparing paths:
# a path can be written more than one way on Windows (C:\Users\ROHIT~1.KHA is C:\Users\rohit.khanna).
$top = @(Invoke-Git $Platform @('rev-parse', '--show-toplevel') 'Finding the client repository')[0]
$folder = "$(@(Invoke-Git $Platform @('rev-parse', '--show-prefix') 'Finding the platform folder')[0])".TrimEnd('/')
# Two layouts, told apart by the path given: a folder inside the client's repository, or the repository's root, where
# the whole repository is the platform. Every check below that looks at "only the platform folder" looks at $scope:
# the folder, or (at the root) the whole repository.
$atRoot = -not $folder
$scope = $(if ($atRoot) { '.' } else { $folder })
$prefix = $(if ($atRoot) { '' } else { "$folder/" })
$where = $(if ($atRoot) { 'the repository root (the whole repository is the platform)' } else { $folder })
$current = @(Invoke-Git $top @('rev-parse', '--abbrev-ref', 'HEAD') 'Reading the client branch')[0]
if ($current -ne $Branch) {
    Stop-Update "the client repository $top is on branch '$current', not '$Branch'. Switch to your own branch first: git -C `"$top`" switch $Branch"
}
$changed = @(Invoke-Git $top @('status', '--porcelain', '--', $scope) 'Checking the platform folder')
if ($changed.Count -gt 0) {
    Stop-Update ("the platform folder has uncommitted changes:`n  " + ($changed -join "`n  ") +
        "`nCommit or discard them (only in $where) and run the update again.")
}
Write-Host "Client repository $top, branch $Branch, platform at $where"
# The client's branch as its remote holds it: changes made there since the last delivery are checked below.
Invoke-Git $top @('pull', '--ff-only') "Updating $Branch (git pull --ff-only)" | Out-Null

# ---- 2. The source folder: a pristine clone of ours, on master, following origin/master
$sourcePrefix = "$(@(Invoke-Git $Source @('rev-parse', '--show-prefix') 'Reading the source folder')[0])"
if ($sourcePrefix) { Stop-Update "$Source is not the root of a clone of our repository." }
$sourceTop = @(Invoke-Git $Source @('rev-parse', '--show-toplevel') 'Reading the source folder')[0]
if ($sourceTop -eq $top) { Stop-Update "the source folder is the client's repository. The source is a separate clone of our repository." }
$sourceChanged = @(Invoke-Git $Source @('status', '--porcelain') 'Checking the source folder')
if ($sourceChanged.Count -gt 0) {
    Stop-Update ("the source folder has changes, and nothing is ever edited there:`n  " + ($sourceChanged -join "`n  ") +
        "`nDiscard them (git -C `"$Source`" checkout -- . ; git -C `"$Source`" clean -fd) and run the update again.")
}
$sourceBranch = @(Invoke-Git $Source @('rev-parse', '--abbrev-ref', 'HEAD') 'Reading the source branch')[0]
if ($sourceBranch -ne 'master') {
    $where = $(if ($sourceBranch -eq 'HEAD') { "a commit of its own ($((@(Invoke-Git $Source @('describe', '--tags', '--always') 'Reading the source commit'))[0]))" } else { "branch '$sourceBranch'" })
    Stop-Update ("the source folder is on $where, not master. Installations follow master. An update made with an older " +
        "script leaves the source folder at a release tag; put it back on master and run the update again:`n" +
        "  git -C `"$Source`" switch master")
}
$upstream = & git -C $Source rev-parse --abbrev-ref --symbolic-full-name '@{u}' 2>$null
if ($LASTEXITCODE -ne 0 -or "$upstream".Trim() -ne 'origin/master') {
    Stop-Update "the source folder's master follows $(if ($upstream) { "'$upstream'" } else { 'nothing' }), not origin/master: it looks like a working repository. Use a separate, pristine clone of our repository (docs\VDI-SETUP.md, `"The source folder and the platform folder`")."
}
$ahead = @(Invoke-Git $Source @('rev-list', '--count', '@{u}..HEAD') 'Comparing the source with origin')[0]
if ([int]$ahead -gt 0) {
    Stop-Update "the source folder's master has $ahead commit(s) not on origin: it is a working repository. Use a separate, pristine clone of our repository (docs\VDI-SETUP.md, `"The source folder and the platform folder`")."
}
$sourceBefore = @(Invoke-Git $Source @('rev-parse', 'HEAD') 'Reading the source commit')[0]
$installed = $null
$record = Join-Path $Platform 'PLATFORM_SOURCE.json'
if (Test-Path $record) {
    try { $installed = "$((Get-Content $record -Raw | ConvertFrom-Json).commit)".Trim() } catch { $installed = $null }
}
# An empty platform folder is a first install. At a repository's root, which is never empty (a new repository often
# holds a README.md and .gitignore of its own), a first install is one with no platform in it yet: PLATFORM_SOURCE.json,
# which every delivery writes, has never been there, neither on disk nor in the repository's history. (Never our
# scripts: they are ours alone, and no delivery leaves them there.) Anything else is an installed platform, whose
# commit must be known: deletions are worked out from it, and without it a client's own file cannot be told from one
# we deleted.
if ($atRoot) {
    $everDelivered = "$(@(Invoke-Git $top @('log', '-1', '--format=%H', 'HEAD', '--', 'PLATFORM_SOURCE.json') 'Looking for an earlier delivery')[0])".Trim()
    $firstInstall = -not (Test-Path $record) -and -not $everDelivered
} else {
    $firstInstall = -not (Get-ChildItem -LiteralPath $Platform -Recurse -File -Force -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -ne '.env' } | Select-Object -First 1)
}
# Fetch first and check, then pull: a refused update leaves the source folder as it found it. --refmap= keeps
# origin/master where it was (master goes only to FETCH_HEAD) until the update is accepted. The owner's tags come
# along as they are on origin, to name the commit when one points at it.
Invoke-Git $Source @('fetch', '--quiet', '--refmap=', 'origin', 'master', '+refs/tags/*:refs/tags/*') 'Fetching our master' | Out-Null
$new = @(Invoke-Git $Source @('rev-parse', 'FETCH_HEAD') 'Reading origin''s master')[0]
$tag = & git -C $Source describe --tags --exact-match $new 2>$null
$tag = $(if ($LASTEXITCODE -eq 0 -and $tag) { "$tag".Trim() } else { $null })

# What is ours alone, as master lists it (scripts\our-side-only.txt): never delivered, and removed where an earlier
# delivery left it. A master from before the list has none.
$ourSideOnly = New-Object 'System.Collections.Generic.HashSet[string]' ([StringComparer]::OrdinalIgnoreCase)
$listed = & git -C $Source -c core.quotepath=false show "${new}:scripts/our-side-only.txt" 2>$null
if ($LASTEXITCODE -eq 0) {
    foreach ($line in @($listed)) {
        $path = "$line".Trim().Replace('\', '/')
        if ($path -and -not $path.StartsWith('#')) { [void]$ourSideOnly.Add($path) }
    }
}

# The installation-specific extensions master holds (backend/app/extensions/<package>/extension.json): delivered only
# when -IncludeExtension names their id; every other one is left out, and removed where an earlier delivery put it.
$extensionRoot = 'backend/app/extensions'
$extensionsIncluded = @()
$extensionsLeftOut = @()
$leftOutPrefixes = @()
$extensionIds = @{}
foreach ($folder in @(& git -C $Source -c core.quotepath=false ls-tree -d --name-only "${new}:$extensionRoot" 2>$null)) {
    $package = "$folder".Trim()
    if (-not $package) { continue }
    $described = & git -C $Source show "${new}:$extensionRoot/$package/extension.json" 2>$null
    if ($LASTEXITCODE -ne 0) { continue }
    try { $id = "$((($described | Out-String) | ConvertFrom-Json).id)".Trim() } catch { $id = '' }
    if (-not $id) { continue }
    $extensionIds[$id] = $package
    if ($IncludeExtension -contains $id) { $extensionsIncluded += "$id ($extensionRoot/$package)" }
    else { $extensionsLeftOut += "$id ($extensionRoot/$package)"; $leftOutPrefixes += "$extensionRoot/$package/" }
}
$unknown = @($IncludeExtension | Where-Object { $_ -and -not $extensionIds.ContainsKey($_) })
if ($unknown.Count -gt 0) {
    Stop-Update ("-IncludeExtension names $($unknown -join ', '), which master ($($new.Substring(0, 12))) does not have. " +
        "Its extensions: $(if ($extensionIds.Count -gt 0) { ($extensionIds.Keys | Sort-Object) -join ', ' } else { 'none' }).")
}
function Test-LeftOut([string]$path) {
    foreach ($p in $leftOutPrefixes) { if ($path.StartsWith($p, [StringComparison]::OrdinalIgnoreCase)) { return $true } }
    return $false
}

# ---- 2b. Changes on the client's branch that our repository has not imported
# The client's commits in the platform folder, other than deliveries (a delivery writes PLATFORM_SOURCE.json), that no
# import has taken: each import records the client commit it took in a Client-Commit trailer, on any of our branches
# (scripts\import-client-changes.ps1). A delivery overwrites their changes to our files: they are listed under a
# warning, so the person delivering knows what to import, and the delivery carries on.
if (-not $firstInstall) {
    Invoke-Git $Source @('fetch', '--quiet', '--refmap=', 'origin', '+refs/heads/*:refs/platform-import/heads/*') 'Fetching our branches, for what has been imported' | Out-Null
    $imported = @(& git -C $Source log '--glob=refs/platform-import/heads/*' '--format=%(trailers:key=Client-Commit,valueonly,separator=%x2C)' 2>$null |
        ForEach-Object { "$_" -split ',' } | ForEach-Object { $_.Trim() } | Where-Object { $_ } | Select-Object -Unique)
    $known = @($imported | Where-Object { Test-Commit $top $_ })
    # Only since the latest delivery: anything older was imported, or was delivered over then, and warned about. At
    # the root this also leaves out the repository's own history from before the platform arrived.
    $lastDelivery = "$(@(Invoke-Git $top @('log', '-1', '--format=%H', 'HEAD', '--', "${prefix}PLATFORM_SOURCE.json") 'Finding the latest delivery')[0])".Trim()
    $notImported = @()
    $range = @('HEAD') + $(if ($known.Count -gt 0 -or $lastDelivery) { @('--not') + $known + @($lastDelivery | Where-Object { $_ }) } else { @() })
    foreach ($line in @(Invoke-Git $top (@('log', '--no-merges', '--format=%H %s') + $range + @('--', $scope)) 'Listing the client''s commits')) {
        $commit = $line.Substring(0, 40)
        $delivery = @(Invoke-Git $top @('diff-tree', '--no-commit-id', '--name-only', '-r', $commit, '--', "${prefix}PLATFORM_SOURCE.json") 'Reading a commit')
        if ($delivery.Count -gt 0) { continue }
        # A commit that only touches paths ours alone (removing a script an older delivery left, say) is nothing to import.
        $theirs = @(Invoke-Git $top @('-c', 'core.quotepath=false', 'diff-tree', '--no-commit-id', '--name-only', '-r', $commit, '--', $scope) 'Reading a commit') |
            Where-Object { -not $ourSideOnly.Contains($_.Substring($prefix.Length)) }
        if (@($theirs).Count -gt 0) { $notImported += "$($commit.Substring(0, 12)) $($line.Substring(41))" }
    }
    if ($notImported.Count -gt 0) {
        $listed = "  " + ($notImported -join "`n  ")
        Write-Host ("Warning: the client's branch has $($notImported.Count) commit(s) in the platform folder that our repository has " +
            "not imported. This delivery overwrites their changes to our files:`n$listed`nTo keep them, import them on our " +
            "machine (scripts\import-client-changes.ps1, docs\VDI-SETUP.md `"Importing a client's changes`") and deliver " +
            "again.") -ForegroundColor Yellow
    }
}

# ---- 3. The installed commit, and never backwards
if (-not $firstInstall) {
    if (-not $installed) {
        Stop-Update ("the platform folder has files but no PLATFORM_SOURCE.json naming the commit of ours it holds. Without " +
            "it, a file we deleted cannot be told from the client's own, so nothing was changed. Ask us which of our " +
            "commits the folder was copied from, then record it: check that commit out in the source folder " +
            "(git -C `"$Source`" checkout <commit>), run the source folder's scripts\write-platform-source.ps1 " +
            "-Source `"$Source`" -Platform `"$Platform`", commit PLATFORM_SOURCE.json to your branch, put the source folder back on master " +
            "(git -C `"$Source`" switch master) and run the update again.")
    }
    if (-not (Test-Commit $Source $installed)) {
        Stop-Update ("the platform folder holds commit $installed (PLATFORM_SOURCE.json), which the source folder does not " +
            "contain: our history was rewritten, or the platform was installed from another repository. Without it, a " +
            "file we deleted cannot be told from the client's own, so nothing was changed. Ask us why; once the source " +
            "folder holds that commit (git -C `"$Source`" fetch origin, or the commit's branch), run the update again.")
    }
}
$old = $(if ($installed -and -not $firstInstall) { $installed } else { $null })
Write-Host "Source $Source`: master $(if ($old) { $old.Substring(0, 12) } else { 'nothing installed' }) -> $($new.Substring(0, 12))$(if ($tag) { " ($tag)" })"

# Both the installed commit and the source folder's own master must be in master's history: a commit that is not
# was installed from another branch, or our history was rewritten.
$why = @()
$lost = @()
if ($old -and $old -ne $new) {
    & git -C $Source merge-base --is-ancestor $old $new
    if ($LASTEXITCODE -ne 0) {
        $why += "master ($($new.Substring(0, 12))) does not descend from the installed commit $($old.Substring(0, 12)): our history was rewritten, or the platform was installed from another branch."
        $lost += @(Invoke-Git $Source @('log', '--oneline', '--no-decorate', "$new..$old") 'Listing the installed commits master lacks')
    }
}
& git -C $Source merge-base --is-ancestor $sourceBefore $new
$sourceForward = $LASTEXITCODE -eq 0
if (-not $sourceForward) {
    $why += "origin's master ($($new.Substring(0, 12))) does not descend from the source folder's master ($($sourceBefore.Substring(0, 12))): our master's history was rewritten."
    foreach ($line in @(Invoke-Git $Source @('log', '--oneline', '--no-decorate', "$new..$sourceBefore") 'Listing the commits master lost')) {
        if ($lost -notcontains $line) { $lost += $line }
    }
}
if ($why.Count -gt 0) {
    if (-not $AllowDowngrade) {
        Stop-Update (($why -join "`n") + "`nCommits that would be lost ($($lost.Count)):`n  " + ($lost -join "`n  ") +
            "`nThe source folder and the platform folder are unchanged. Ask why our master changed; to install it anyway, losing those, run again with -AllowDowngrade.")
    }
    Write-Host ('Going backwards (-AllowDowngrade): ' + ($why -join "`n  ")) -ForegroundColor Yellow
    Write-Host "These will be lost from the platform folder ($($lost.Count)):`n  $($lost -join "`n  ")" -ForegroundColor Yellow
}
if ($sourceForward) {
    Invoke-Git $Source @('pull', '--ff-only', '--quiet', 'origin', 'master') 'Bringing the source folder to origin/master (git pull --ff-only)' | Out-Null
} else {
    # Only with -AllowDowngrade. The source folder holds nothing of its own (checked above), so nothing of ours is lost here.
    Invoke-Git $Source @('fetch', '--quiet', 'origin') 'Fetching origin''s rewritten master' | Out-Null
    Invoke-Git $Source @('reset', '--hard', '--quiet', $new) 'Moving the source folder to origin''s rewritten master' | Out-Null
}
if (@(Invoke-Git $Source @('rev-parse', 'HEAD') 'Reading the source commit')[0] -ne $new) {
    Stop-Update "the source folder did not reach origin's master $new."
}

# ---- 4. Copy
# The client's own files that ours replace: committed there, never ours (not in the installed commit), and different
# from our file of the same name. At a repository's root, typically the README.md and .gitignore it was created with.
$ourNew = @(Invoke-Git $Source @('-c', 'core.quotepath=false', 'ls-tree', '-r', $new) 'Listing our files')
# What this delivery puts in the platform folder: every file of master but those ours alone, and PLATFORM_SOURCE.json.
# Each must end up tracked in the client's repository and on disk (step 7).
$delivered = @($ourNew | ForEach-Object { ("$_" -split "`t", 2)[1] } | Where-Object { -not $ourSideOnly.Contains($_) -and -not (Test-LeftOut $_) }) + @('PLATFORM_SOURCE.json')
$wasOurs = New-Object 'System.Collections.Generic.HashSet[string]' ([StringComparer]::OrdinalIgnoreCase)
if ($old) {
    foreach ($path in @(Invoke-Git $Source @('-c', 'core.quotepath=false', 'ls-tree', '-r', '--name-only', $old) 'Listing the installed files')) { [void]$wasOurs.Add($path) }
}
$theirBlobs = @{}
foreach ($entry in @(Invoke-Git $top @('-c', 'core.quotepath=false', 'ls-files', '-s', '--', $scope) 'Listing the platform folder''s files')) {
    $info, $path = $entry -split "`t", 2
    $theirBlobs[$path.Substring($prefix.Length).ToLowerInvariant()] = ($info -split ' ')[1]
}
$replaced = @()
foreach ($entry in $ourNew) {
    $info, $path = $entry -split "`t", 2
    if ($ourSideOnly.Contains($path) -or (Test-LeftOut $path)) { continue }
    $theirBlob = $theirBlobs[$path.ToLowerInvariant()]
    if ($theirBlob -and -not $wasOurs.Contains($path) -and $theirBlob -ne ($info -split ' ')[2]) { $replaced += $path }
}

# Never copied: the paths ours alone, named by their full path in the source folder (robocopy /XF takes full paths).
$notCopied = @($ourSideOnly | ForEach-Object { Join-Path $Source ($_.Replace('/', '\')) })
# Never copied either: the extension folders this delivery leaves out, by their full path (robocopy /XD takes them).
$foldersLeftOut = @($leftOutPrefixes | ForEach-Object { Join-Path $Source ($_.TrimEnd('/').Replace('/', '\')) })
& robocopy $Source $Platform /E /XD .git .venv node_modules @foldersLeftOut /XF .env @notCopied /R:1 /W:1 /NFL /NDL /NJH /NJS /NP | Out-Null
$copied = $LASTEXITCODE
if ($copied -ge 8) { Stop-Update "robocopy failed (exit code $copied): the platform folder may be partly copied. Fix the cause and run the update again." }
Write-Host "Copied (robocopy exit code $copied)"
if ($replaced.Count -gt 0) {
    Write-Host "Replaced with ours, the client's own file of the same name ($($replaced.Count)):`n  $($replaced -join "`n  ")"
}

# ---- 5. Files we deleted or renamed: in the installed commit, not in the new one
# Worked out in the source folder, which holds both commits, whichever folder this script runs from. With
# --no-renames a rename is the deletion of the old name and the addition of the new. Nothing else is ever removed.
$removed = 0
if ($old -and $old -ne $new) {
    foreach ($path in @(Invoke-Git $Source @('-c', 'core.quotepath=false', 'diff', '--name-only', '--no-renames', '--diff-filter=D', $old, $new) 'Listing the files we deleted or renamed')) {
        $target = Join-Path $Platform ($path.Replace('/', '\'))
        if (Test-Path -LiteralPath $target -PathType Leaf) {
            Remove-Item -LiteralPath $target -Force
            $removed++
            $parent = Split-Path -Parent $target
            while ($parent.Length -gt $Platform.Length -and -not (Get-ChildItem -LiteralPath $parent -Force)) {
                Remove-Item -LiteralPath $parent -Force
                $parent = Split-Path -Parent $parent
            }
        }
    }
}
Write-Host "Removed $removed file(s) we deleted or renamed"

# Paths ours alone that an earlier delivery left in the platform folder: removed, and listed.
$ourSideRemoved = @()
foreach ($path in @($ourSideOnly | Sort-Object)) {
    $target = Join-Path $Platform ($path.Replace('/', '\'))
    if (Test-Path -LiteralPath $target -PathType Leaf) {
        Remove-Item -LiteralPath $target -Force
        $ourSideRemoved += $path
        $parent = Split-Path -Parent $target
        while ($parent.Length -gt $Platform.Length -and -not (Get-ChildItem -LiteralPath $parent -Force)) {
            Remove-Item -LiteralPath $parent -Force
            $parent = Split-Path -Parent $parent
        }
    }
}
if ($ourSideRemoved.Count -gt 0) {
    Write-Host "Removed, ours alone and never delivered (scripts\our-side-only.txt) ($($ourSideRemoved.Count)):`n  $($ourSideRemoved -join "`n  ")"
}

# Files of an extension this delivery leaves out that an earlier delivery put there: removed, and listed. Only files
# that were ours (in the installed commit): nothing of the client's own is ever touched.
$extensionRemoved = @()
foreach ($path in @($wasOurs | Where-Object { Test-LeftOut $_ } | Sort-Object)) {
    $target = Join-Path $Platform ($path.Replace('/', '\'))
    if (Test-Path -LiteralPath $target -PathType Leaf) {
        Remove-Item -LiteralPath $target -Force
        $extensionRemoved += $path
        $parent = Split-Path -Parent $target
        while ($parent.Length -gt $Platform.Length -and -not (Get-ChildItem -LiteralPath $parent -Force)) {
            Remove-Item -LiteralPath $parent -Force
            $parent = Split-Path -Parent $parent
        }
    }
}
if ($extensionRemoved.Count -gt 0) {
    Write-Host "Removed, an extension this delivery leaves out ($($extensionRemoved.Count)):`n  $($extensionRemoved -join "`n  ")"
}
Write-Host "Extensions included: $(if ($extensionsIncluded.Count -gt 0) { $extensionsIncluded -join ', ' } else { 'none' })"
Write-Host "Extensions left out: $(if ($extensionsLeftOut.Count -gt 0) { $extensionsLeftOut -join ', ' } else { 'none' })"

# The client's own files: committed in the platform folder, in neither the installed commit nor the new one. Kept.
$platformFiles = New-Object 'System.Collections.Generic.HashSet[string]' ([StringComparer]::OrdinalIgnoreCase)
foreach ($commit in @($old, $new) | Where-Object { $_ }) {
    foreach ($path in @(Invoke-Git $Source @('-c', 'core.quotepath=false', 'ls-tree', '-r', '--name-only', $commit) 'Listing our files')) {
        [void]$platformFiles.Add($path)
    }
}
$theirs = @()
foreach ($tracked in @(Invoke-Git $top @('-c', 'core.quotepath=false', 'ls-files', '--', $scope) 'Listing the platform folder''s files')) {
    $path = $tracked.Substring($prefix.Length)
    if ($path -ne 'PLATFORM_SOURCE.json' -and -not $platformFiles.Contains($path) -and -not $ourSideOnly.Contains($path)) { $theirs += $path }
}
if ($theirs.Count -gt 0) {
    Write-Host "Kept, not part of the platform ($($theirs.Count)):`n  $($theirs -join "`n  ")"
}

# ---- 6. Which of our commits this is
# The copy just placed in the platform folder, whichever folder this script was started from, and the files it
# delivers: never an extension folder this delivery leaves out, which preflight would otherwise look for. Kept as it is
# when neither has changed: a run with nothing new commits nothing. Rewritten when only the file list has (another
# -IncludeExtension, or a record from before left-out extensions were left out of it), keeping its previous commit.
$recordedFiles = @()
$recordedPrevious = $null
if (Test-Path $record) {
    try {
        $recorded = Get-Content $record -Raw | ConvertFrom-Json
        $recordedFiles = @($recorded.files | Where-Object { $_ })
        $recordedPrevious = $recorded.previousCommit
    } catch { $recordedFiles = @() }
}
$wantedFiles = @($delivered | Where-Object { $_ -ne 'PLATFORM_SOURCE.json' })
$filesStale = $recordedFiles.Count -gt 0 -and
    @(Compare-Object ($recordedFiles | Sort-Object -Unique) ($wantedFiles | Sort-Object -Unique)).Count -gt 0
if ($installed -ne $new -or $filesStale) {
    $previous = $(if ($installed -ne $new) { "$old" } else { "$recordedPrevious" })
    & (Join-Path $Source 'scripts\write-platform-source.ps1') -Source $Source -Platform $Platform -Previous $previous -LeftOut $leftOutPrefixes
    if ($LASTEXITCODE -and $LASTEXITCODE -ne 0) { Stop-Update 'writing PLATFORM_SOURCE.json failed.' }
}

# ---- 7. Commit only the platform folder
Invoke-Git $top @('add', '-A', '--', $scope) 'Staging the platform folder' | Out-Null
# Every file we deliver is staged, even when the client's ignore rules match it: a shared repository's .gitignore
# (the Visual Studio template's, say) often ignores artifacts/ or bin/, which would silently leave such a file of ours
# out of the client's repository. Exactly those paths are forced; nothing else the rules ignore is ever staged.
$hidden = Get-Ignored $delivered
if ($hidden.Count -gt 0) {
    $paths = @($hidden.Keys)
    for ($i = 0; $i -lt $paths.Count; $i += 100) {
        $chunk = @($paths[$i..([Math]::Min($i + 99, $paths.Count - 1))] | ForEach-Object { "$prefix$_" })
        Invoke-Git $top (@('--literal-pathspecs', 'add', '-f', '--') + $chunk) 'Staging our files the client''s ignore rules match' | Out-Null
    }
    Write-Host ("Staged although the client's ignore rules match them ($($hidden.Count)):`n  " +
        (($paths | ForEach-Object { "$_ ($($hidden[$_]))" }) -join "`n  "))
}
$staged = @(Invoke-Git $top @('diff', '--cached', '--name-only', '--', $scope) 'Listing the staged files')
if ($staged.Count -eq 0) {
    Write-Host 'Nothing changed in the platform folder: no commit.'
} else {
    $title = "Modernization platform: update to $($new.Substring(0, 12))$(if ($tag) { " ($tag)" })"
    $message = "$title`n`nSource commit: $new`nPrevious source commit: $(if ($old) { $old } else { 'none (first install)' })$(if ($tag) { "`nTag: $tag" })`nFiles: $($staged.Count) changed in $(if ($atRoot) { 'the repository' } else { $folder })"
    Invoke-Git $top @('commit', '-q', '-m', $message, '--', $scope) 'Committing the platform folder' | Out-Null
    $commit = @(Invoke-Git $top @('rev-parse', '--short', 'HEAD') 'Reading the commit')[0]
    Write-Host "Committed $commit on $Branch`: $($staged.Count) file(s) in $where"
}

# ---- 7b. Every delivered file is tracked and on disk
# Before anything is pushed: a file of ours the client's repository does not track is missing for everyone who pulls
# the branch. Each is named, with the ignore rule that matched it.
$tracked = New-Object 'System.Collections.Generic.HashSet[string]' ([StringComparer]::OrdinalIgnoreCase)
foreach ($path in @(Invoke-Git $top @('-c', 'core.quotepath=false', 'ls-files', '--', $scope) 'Listing the tracked files')) {
    [void]$tracked.Add($path.Substring($prefix.Length))
}
$untracked = @($delivered | Where-Object { -not $tracked.Contains($_) })
$absent = @($delivered | Where-Object { -not (Test-Path -LiteralPath (Join-Path $Platform ($_.Replace('/', '\')))) })
if ($untracked.Count -gt 0 -or $absent.Count -gt 0) {
    $rules = Get-Ignored $untracked -NoIndex
    $lines = @($untracked | ForEach-Object { "$_`: not tracked in the client's repository$(if ($rules.Contains($_)) { ", ignored by $($rules[$_])" })" }) +
             @($absent | ForEach-Object { "$_`: not on disk in the platform folder" })
    Write-Host ''
    Write-Host ("Stopped: the delivery is incomplete, $($lines.Count) file(s) of ours:`n  " + ($lines -join "`n  ") +
        "`nNothing was pushed. Anyone who pulls the branch would lack these files. Fix the cause (a rule shown above is in " +
        "the client's .gitignore), then run the update again: it stages every file of ours.") -ForegroundColor Red
    exit 1
}
Write-Host "Every delivered file ($($delivered.Count)) is tracked and on disk."

# ---- 8. Push, only your branch
if ($Push) {
    Invoke-Git $top @('push', 'origin', "refs/heads/$Branch`:refs/heads/$Branch") "Pushing $Branch" | Out-Null
    Write-Host "Pushed $Branch"
}

Write-Host ''
Write-Host 'Update complete. Now run bootstrap, then restart the backend:' -ForegroundColor Green
Write-Host "  cd `"$Platform`"; powershell -ExecutionPolicy Bypass -File .\scripts\bootstrap.ps1"
Write-Host '  then stop the backend (Ctrl+C in its window) and start it again (docs\VDI-SETUP.md Part 1, "Starting").'
