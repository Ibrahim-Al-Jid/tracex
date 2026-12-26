// A placeholder package name: no advisory can name it, so this tree stays quiet whatever the snapshot carries. The tree still holds a lockfile, so the scanner parses it and records that it read it - the quiet is the absence of a match, not the absence of a manifest.
module example.com/fixture-clean

go 1.21

require example.com/tracex-fixture v1.0.0
