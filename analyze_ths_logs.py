
log_path = 'logs/ths_logs.log'
with open(log_path, 'r') as f:
    lines = f.readlines()

success_count = 0
for i in range(len(lines) - 1):
    line = lines[i]
    next_line = lines[i+1]
    
    if "买入信号" in line:
        if "WARN" not in next_line:
            print(f"Success Buy Candidate: {line.strip()}")
            print(f"Next Line: {next_line.strip()}")
            success_count += 1

print(f"Total potential success buys found: {success_count}")
