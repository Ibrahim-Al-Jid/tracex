// The fix for a vulnerable dependency is to stop depending on it. A version bump cannot be shown against the pinned snapshot, so what this fixture proves is the removal, not the upgrade. The capability's limitation records that.
module example.com/fixture-fixed

go 1.21

require example.com/tracex-fixture v1.0.0
