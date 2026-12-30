module example.com/lab-net-unix-wildcard

sgo 0.34.0
app unwebtest
grant listen unix:handlers/*
grant connect unix:handlers/*
grant listen unix:@runtime/*
grant connect unix:@runtime/*
