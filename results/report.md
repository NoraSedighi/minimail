# MiniMail network test report

## Setup

- Services: `mail-a`, `mail-b`, `reference`, `nameserver`
- Test file: 1,048,576 bytes
- Loss test: `tc netem delay 10ms loss 1%` on `mail-a` egress
- Capture point: `mail-a` interface `eth0`

## Results

| Mode | Bytes | Duration | Result |
| --- | ---: | ---: | --- |
| Normal | 1,048,576 | 0.021927 s | Success; downloaded size and SHA-256 matched |
| 1% loss + 10 ms delay | 1,048,576 | 1.402142 s | Success; downloaded size and SHA-256 matched |

The impaired transfer took about 63.9 times longer. TCP still delivered the complete file. During the captured run, `tc -s qdisc` reported 835 sent packets and 4 dropped packets. The loss rate is random; the configured rate was 1%.

## Packet evidence

- TCP connection: frame 253 is the SYN from `10.0.0.2` to `10.0.0.3:2525`.
- DNS: frame 249 is the MX query for `b.test`; frame 251 is the A query for `mail.b.test`.
- TCP retransmission: Wireshark/TShark marks frames 355-359 and 365 as retransmissions. Frame 355 is one example.

The matching capture is `minimail-packet-loss.pcap`. The transfer also completed successfully in both directions with the supplied `c.test` reference server, including an attachment.
