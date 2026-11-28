export interface DbcSignal {
  name: string
  start_bit: number
  length: number
  scale: number
  offset: number
  min: number | null
  max: number | null
  unit: string
  is_signed: boolean
}

export interface DbcMessage {
  frame_id: number
  name: string
  dlc: number
  sender: string
  signals: DbcSignal[]
  cycle_time: number | null
}

export interface DbcMessagesResponse {
  messages: DbcMessage[]
}
