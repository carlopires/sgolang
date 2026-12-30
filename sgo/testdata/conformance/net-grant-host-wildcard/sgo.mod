module example.com/net-grant-host-wildcard

sgo 0.31.0
grant connect *.example.com:443
grant connect *:8443
grant connect api.other.test:*
