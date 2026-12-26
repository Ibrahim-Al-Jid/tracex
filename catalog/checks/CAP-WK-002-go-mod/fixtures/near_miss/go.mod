// jwt-go-fixture is not the jwt-go module: close in name to the vulnerable package, and named by no advisory in the snapshot, so the tree stays quiet without depending on which versions of the jwt-go module are affected this week.
module example.com/fixture-near-miss

go 1.21

require example.com/jwt-go-fixture v1.0.0
