#!/bin/bash

# check.sh - BMC信息检查脚本（修复遍历问题）
# 修复了CPU和内存信息遍历的问题，并优化了错误处理

# 设置环境变量（实际使用时应从外部传入）
BmcIP=${BMC_IP:-172.22.35.168}
UserName=${BMC_USER:-toutiao}
Password=${BMC_PASS:-"toutiao!@#"}
redfish_port=${REDFISH_PORT:-443}
ipmi_port=${IPMI_PORT:-623}
SystemId=${SYSTEM_ID:-0}  # 默认系统ID

# 历史记录目录
HISTORY_DIR="./check_history"
mkdir -p "$HISTORY_DIR"

# 错误计数器
error_count=0

# 标准化输出函数
normalize_output() {
    local data="$1"
    if [ -z "$data" ]; then
        echo ""
        return
    fi
    
    if echo "$data" | jq empty >/dev/null 2>&1; then
        # JSON数据：使用jq排序键
        echo "$data" | jq -S .
    else
        # 文本数据：移除多余空格和空行
        echo "$data" | sed 's/^[ \t]*//;s/[ \t]*$//' | grep -v '^$'
    fi
}

# 获取Redfish Token
get_redfish_token() {
    local session_file=".$BmcIP.session"
    local response=$(curl -k -s -w "%{http_code}" -H "Content-Type:application/json" \
        "https://$BmcIP:$redfish_port/redfish/v1/SessionService/Sessions" \
        -d '{"UserName": "'"$UserName"'", "Password": "'"$Password"'"}' -X POST)
    
    local http_code=${response: -3}
    local content=${response%???}
    
    if [ "$http_code" -ne 200 ] && [ "$http_code" -ne 201 ]; then
        echo "错误: 获取Token失败, HTTP状态码: $http_code"
        echo "响应内容:"
        echo "$content"
        return 1
    fi
    
    echo "$content" > "$session_file"
    token=$(cat "$session_file" | sed 's/,/\n/g' | grep "X-Auth-Token" | sed 's/:/\n/g' | sed '1d' | sed 's/"//g' | sed 's/}//g' | sed 's/ //g')
    session_id=$(cat "$session_file" | sed 's/,/\n/g' | grep "Id" | sed 's/:/\n/g' | sed '1d' | sed 's/"//g' | sed 's/ //g')
    rm -f "$session_file"
    
    if [ -z "$token" ]; then
        echo "错误: 无法从响应中提取Token"
        return 1
    fi
    
    echo "成功获取Redfish Token"
    return 0
}

# 清理Redfish Session
cleanup_session() {
    if [ -n "$token" ] && [ -n "$session_id" ]; then
        echo "清理Redfish会话: $session_id"
        curl -k -s -X DELETE -H "X-Auth-Token: $token" \
            "https://$BmcIP:$redfish_port/redfish/v1/SessionService/Sessions/$session_id" >/dev/null
    fi
}

# 发送Redfish GET请求
redfish_get() {
    local url="$1"
    local response=$(curl -k -s -w "%{http_code}" -H "X-Auth-Token: $token" "$url")
    local http_code=${response: -3}
    local content=${response%???}
    
    if [ "$http_code" -ne 200 ]; then
        echo "错误: 请求失败 - $url"
        echo "HTTP状态码: $http_code"
        echo "响应内容:"
        echo "$content"
        return 1
    fi
    
    echo "$content"
    return 0
}

# Redfish健康灯检查
check_health_led() {
    local item_name="redfish_整机状态_健康灯检查"
    local url="https://$BmcIP:$redfish_port/redfish/v1/Systems/$SystemId/Oem/Bytedance/Led"
    local response=$(redfish_get "$url")
    [ $? -ne 0 ] && return
    
    local current_result=$(normalize_output "$response")
    compare_with_baseline "$item_name" "$current_result"
}

# 主板资产信息检查
check_mainboard_fru() {
    local item_name="redfish_主板_资产信息"
    local url="https://$BmcIP:$redfish_port/redfish/v1/Systems/$SystemId/Oem/Bytedance/FRU"
    local response=$(redfish_get "$url")
    [ $? -ne 0 ] && return
    
    local current_result=$(normalize_output "$response")
    compare_with_baseline "$item_name" "$current_result"
}

# CPU信息检查（修复遍历问题）
check_cpu_info() {
    local item_name="redfish_cpu_资产信息"
    local url="https://$BmcIP:$redfish_port/redfish/v1/Systems/$SystemId/Processors"
    local response=$(redfish_get "$url")
    [ $? -ne 0 ] && return
    
    # 提取所有CPU链接
    local cpu_links=$(echo "$response" | jq -r '.Members[]."@odata.id"')
    if [ -z "$cpu_links" ]; then
        echo "错误: 未找到CPU成员链接"
        return
    fi
    
    local current_result=""
    for cpu_path in $cpu_links; do
        local cpu_url="https://$BmcIP:$redfish_port$cpu_path"
        echo "正在检查CPU: $cpu_url"
        
        local cpu_response=$(redfish_get "$cpu_url")
        [ $? -ne 0 ] && continue
        
        current_result+=$(normalize_output "$cpu_response")
        current_result+=$'\n'  # 添加分隔符
    done
    
    compare_with_baseline "$item_name" "$current_result"
}

# 内存资产信息检查（修复遍历问题）
check_memory_info() {
    local item_name="redfish_内存_资产信息"
    local url="https://$BmcIP:$redfish_port/redfish/v1/Systems/$SystemId/Memory"
    local response=$(redfish_get "$url")
    [ $? -ne 0 ] && return
    
    # 提取所有内存链接
    local mem_links=$(echo "$response" | jq -r '.Members[]."@odata.id"')
    if [ -z "$mem_links" ]; then
        echo "错误: 未找到内存成员链接"
        return
    fi
    
    local current_result=""
    for mem_path in $mem_links; do
        local mem_url="https://$BmcIP:$redfish_port$mem_path"
        echo "正在检查内存: $mem_url"
        
        local mem_response=$(redfish_get "$mem_url")
        [ $? -ne 0 ] && continue
        
        current_result+=$(normalize_output "$mem_response")
        current_result+=$'\n'  # 添加分隔符
    done
    
    compare_with_baseline "$item_name" "$current_result"
}

# PCIeSwitch信息检查
check_pcie_switch() {
    local item_name="redfish_PCIE设备_资产信息-PCIeSwitch"
    local url="https://$BmcIP:$redfish_port/redfish/v1/Oem/Bytedance/PCIeSwitchInfo"
    local response=$(redfish_get "$url")
    [ $? -ne 0 ] && return
    
    local current_result=$(normalize_output "$response")
    compare_with_baseline "$item_name" "$current_result"
}

# 执行IPMI命令
run_ipmi_command() {
    local command="$1"
    local output=$(ipmitool -I lanplus -H $BmcIP -U $UserName -P "$Password" -p $ipmi_port $command 2>&1)
    
    if [ $? -ne 0 ]; then
        echo "IPMI命令执行失败: $command"
        echo "错误输出:"
        echo "$output"
        return 1
    fi
    
    echo "$output"
    return 0
}

# IPMI网络信息检查
check_ipmi_lan() {
    local item_name="ipmitool_LANinfo_设置信息"
    local output=$(run_ipmi_command "lan print 1")
    [ $? -ne 0 ] && return
    
    local current_result=$(normalize_output "$output")
    compare_with_baseline "$item_name" "$current_result"
}

# BMC信息检查
check_ipmi_mc() {
    local item_name="ipmitool_BMCinfo_BMC信息"
    local output=$(run_ipmi_command "mc info")
    [ $? -ne 0 ] && return
    
    local current_result=$(normalize_output "$output")
    compare_with_baseline "$item_name" "$current_result"
}

# FRU信息检查
check_ipmi_fru() {
    local item_name="ipmitool_Fruinfo_FRU信息"
    local output=$(run_ipmi_command "fru")
    [ $? -ne 0 ] && return
    
    local current_result=$(normalize_output "$output")
    compare_with_baseline "$item_name" "$current_result"
}

# 与基线比较函数
compare_with_baseline() {
    local item_name="$1"
    local current_result="$2"
    local baseline_file="$HISTORY_DIR/$item_name.baseline"
    
    # 创建或更新基线
    if [ ! -f "$baseline_file" ]; then
        echo "$current_result" > "$baseline_file"
        echo "首次运行: $item_name 已创建基线"
        return 0
    fi
    
    # 比较当前结果与基线
    local baseline_result=$(cat "$baseline_file")
    if ! diff -q <(echo "$baseline_result") <(echo "$current_result") >/dev/null; then
        echo "错误: $item_name 与基线不一致!"
        echo "=== 差异详情 ==="
        diff -u <(echo "$baseline_result" | grep -iv "voltage|") <(echo "$current_result")
        echo "================"
        ((error_count++))
    else
        echo "通过: $item_name 与基线一致"
    fi
}

# 主检查流程
main() {
    # 获取Redfish Token
    get_redfish_token || {
        echo "无法获取Redfish Token，退出检查"
        exit 1
    }
    
    # 注册退出时清理会话
    trap cleanup_session EXIT
    
    echo "开始检查BMC信息..."
    
    # 执行所有检查项
    check_health_led
    check_mainboard_fru
    check_cpu_info
    check_memory_info
    check_pcie_switch
    check_ipmi_lan
    check_ipmi_mc
    check_ipmi_fru
    
    # 输出总结
    if [ $error_count -gt 0 ]; then
        echo "检查失败! 共发现 $error_count 个不一致项"
        exit 1
    else
        echo "所有检查项通过! 结果一致"
        exit 0
    fi
}

# 执行主函数
main