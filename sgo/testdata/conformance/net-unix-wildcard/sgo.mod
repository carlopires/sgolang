module example.com/net-unix-wildcard

sgo 0.34.0
grant dir work . rw
grant listen unix:handlers/*
grant connect unix:handlers/*
