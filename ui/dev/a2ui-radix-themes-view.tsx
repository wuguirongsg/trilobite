import { useState } from "react";
import * as ToggleGroup from "@radix-ui/react-toggle-group";
import {
  Badge, Button, Card, CheckboxCards, Flex, Heading, Table, Tabs, Text, Theme,
} from "@radix-ui/themes";
import { trialOptions, trialRows } from "./a2ui-radix-fixture";

const focusOptions = ["键盘操作", "紧凑间距", "明暗配色"];

export function RadixThemesView({ appearance, scaling }: {
  appearance: "light" | "dark";
  scaling: "90%" | "95%" | "100%";
}) {
  const [selected, setSelected] = useState("");
  const [focus, setFocus] = useState<string[]>([]);
  const [focusSubmitted, setFocusSubmitted] = useState(false);

  return (
    <Theme appearance={appearance} accentColor="jade" grayColor="sage" radius="small" scaling={scaling} panelBackground="solid" className="themes-trial-theme">
      <Card size="2" variant="surface" className="themes-trial-card">
        <Flex direction="column" gap="5">
          <header className="themes-trial-content-header">
            <Heading as="h1" size="6">A2UI Sprint 未收口项与下一步</Heading>
            <Text as="p" size="2" color="gray">固定结构样本，用于检查紧凑度与键盘交互。</Text>
          </header>
          <Text as="p" size="2">本 Sprint 有 8 项待收口，其中 5 项需要在真实生成场景中验证。</Text>

          <section aria-labelledby="themes-open-title">
            <Flex align="center" justify="between" gap="2" mb="2">
              <Heading id="themes-open-title" as="h2" size="4">未收口项</Heading>
              <Badge size="1" variant="soft">8 项</Badge>
            </Flex>
            <Text as="p" size="1" color="gray" mb="2">按优先级梳理</Text>
            <Tabs.Root defaultValue="tasks">
              <Tabs.List size="1" aria-label="未收口项视图">
                <Tabs.Trigger value="tasks">任务</Tabs.Trigger>
                <Tabs.Trigger value="details">验收说明</Tabs.Trigger>
              </Tabs.List>
              <Tabs.Content value="tasks" mt="3">
                <Table.Root size="1" variant="surface">
                  <Table.Header><Table.Row>
                    <Table.ColumnHeaderCell>功能</Table.ColumnHeaderCell>
                    <Table.ColumnHeaderCell>优先级</Table.ColumnHeaderCell>
                    <Table.ColumnHeaderCell>主要卡点</Table.ColumnHeaderCell>
                  </Table.Row></Table.Header>
                  <Table.Body>
                    {trialRows.map(([name, priority, issue]) => (
                      <Table.Row key={name}>
                        <Table.RowHeaderCell>{name}</Table.RowHeaderCell>
                        <Table.Cell><Badge size="1" color={priority === "P0" ? "ruby" : "gray"} variant="soft">{priority}</Badge></Table.Cell>
                        <Table.Cell>{issue}</Table.Cell>
                      </Table.Row>
                    ))}
                  </Table.Body>
                </Table.Root>
              </Tabs.Content>
              <Tabs.Content value="details" mt="3">
                <Text size="2">使用方向键切换页签；选择下一步时，方向键仅移动焦点，按 Space 或 Enter 才提交。</Text>
              </Tabs.Content>
            </Tabs.Root>
          </section>

          <section aria-labelledby="themes-next-title">
            <Heading id="themes-next-title" as="h2" size="4" mb="1">下一步先做哪个？</Heading>
            <Text as="p" size="1" color="gray" mb="3">点一项即可提交</Text>
            <ToggleGroup.Root type="single" value={selected} onValueChange={(value) => { if (value) setSelected(value); }} aria-label="下一步先做哪个？" className="themes-trial-options">
              {trialOptions.map((option) => (
                <ToggleGroup.Item key={option} value={option} asChild>
                  <Button type="button" size="2" variant={selected === option ? "solid" : "soft"} className="themes-trial-option">{option}</Button>
                </ToggleGroup.Item>
              ))}
            </ToggleGroup.Root>
            {selected ? <Text as="p" size="1" color="gray" mt="2">本地预览已选择：{selected}</Text> : null}
          </section>

          <section aria-labelledby="themes-focus-title">
            <Heading id="themes-focus-title" as="h2" size="4" mb="1">验收时关注什么？</Heading>
            <Text as="p" size="1" color="gray" mb="3">多选后确认提交</Text>
            <CheckboxCards.Root value={focus} onValueChange={setFocus} size="1" variant="surface" columns="repeat(auto-fit, minmax(150px, 1fr))" gap="2">
              {focusOptions.map((option) => <CheckboxCards.Item key={option} value={option} disabled={focusSubmitted}>{option}</CheckboxCards.Item>)}
            </CheckboxCards.Root>
            <Button type="button" size="1" mt="3" disabled={focus.length === 0 || focusSubmitted} onClick={() => setFocusSubmitted(true)}>{focusSubmitted ? "已确认" : "确认关注点"}</Button>
          </section>
        </Flex>
      </Card>
    </Theme>
  );
}
