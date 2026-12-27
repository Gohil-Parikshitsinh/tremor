import { useState } from 'react'
import { LabellingScreen } from './components/LabellingScreen'
import { SetupScreen } from './components/SetupScreen'
import { useLocalStorage } from './hooks/useLocalStorage'

export function LabellingApp() {
  const [storedLabeller, setStoredLabeller] = useLocalStorage('tremor_labeller_name')
  const [storedSample, setStoredSample] = useLocalStorage('tremor_label_sample')
  const [setupDone, setSetupDone] = useState(Boolean(storedLabeller))

  if (!setupDone) {
    return (
      <SetupScreen
        initialLabeller={storedLabeller}
        initialSample={storedSample}
        onStart={(labeller, sample) => {
          setStoredLabeller(labeller)
          setStoredSample(sample)
          setSetupDone(true)
        }}
      />
    )
  }

  return (
    <LabellingScreen
      labeller={storedLabeller}
      sample={storedSample}
      onChangeSetup={() => setSetupDone(false)}
    />
  )
}
